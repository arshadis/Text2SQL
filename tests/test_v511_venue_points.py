"""Check ordinary football scoring and regression of model repair, not gold SQL."""
import unittest
from app.aggregate_repair import venue_points_candidate, VENUE_POINTS_ISSUE
from app.db import execute_readonly
from app.semantic_checks import inspect
from app.pipeline import answer


def statement(expr, where='', limit=''):
    return (f'SELECT t.name AS team_name, SUM({expr}) AS points '
            f'FROM v_team_match f JOIN team t ON t.team_id=f.team_id {where} '
            f'GROUP BY t.team_id ORDER BY points DESC,t.name ASC {limit}').strip()


def independent(side, max_round=None):
    # Python reduction of the documented per-team observations, independent
    # of the SQL SUM/CASE expression used by the app.
    teams=dict(execute_readonly('SELECT team_id,name FROM team')['rows'])
    totals={}
    for team_id in teams:
        raw=execute_readonly(f"SELECT home_team_id,away_team_id,home_goals,away_goals,round FROM match WHERE status IN ('finished','awarded') AND (home_team_id={int(team_id)} OR away_team_id={int(team_id)})")
        assert not raw['truncated']
        for home,away,hg,ag,rnd in raw['rows']:
            if max_round is not None and rnd>max_round:continue
            totals.setdefault(team_id,0)
            if (side=='home' and home==team_id): gf,ga=hg,ag
            elif (side=='away' and away==team_id): gf,ga=ag,hg
            else:continue
            totals[team_id]+=3 if gf>ga else 1 if gf==ga else 0
    return sorted([[teams[k],v] for k,v in totals.items()],key=lambda row:(-row[1],row[0]))


class VenuePointTests(unittest.TestCase):
    def test_bad_case_for_each_venue(self):
        for side in ('home','away'):
            with self.subTest(side=side):
                question=f'Which clubs earned the most points {side}?'
                bad=statement(f"CASE WHEN f.venue='{side}' THEN 3 WHEN f.outcome='D' THEN 1 ELSE 0 END")
                self.assertIn(VENUE_POINTS_ISSUE,inspect(question,bad,execute_readonly(bad)))
                fixed=venue_points_candidate(question,bad)
                self.assertIsNotNone(fixed)
                self.assertEqual(execute_readonly(fixed)['rows'], independent(side))
                self.assertNotIn(VENUE_POINTS_ISSUE,inspect(question,fixed,execute_readonly(fixed)))

    def test_unscoped_simple_case_and_preserve_week_filter_and_top_n(self):
        question='Top 4 clubs by away points in week 3 or earlier'
        bad=statement("CASE f.outcome WHEN 'W' THEN 3 WHEN 'D' THEN 1 ELSE 0 END",'WHERE f.round <= 3','LIMIT 4')
        fixed=venue_points_candidate(question,bad)
        self.assertIn('WHERE f.round <= 3',fixed)
        self.assertTrue(fixed.endswith('LIMIT 4'))
        self.assertEqual(execute_readonly(fixed)['rows'], independent('away',3)[:4])

    def test_correct_cases_not_rewritten(self):
        q='Which clubs have the most points at home?'
        correct=[statement("CASE WHEN f.venue='home' AND f.outcome='W' THEN 3 WHEN f.venue='home' AND f.outcome='D' THEN 1 ELSE 0 END"),
                 statement("CASE f.outcome WHEN 'W' THEN 3 WHEN 'D' THEN 1 ELSE 0 END", "WHERE f.venue='home'")]
        for sql in correct:self.assertIsNone(venue_points_candidate(q,sql))

    def test_unrecognized_case_and_comparison_not_rewritten(self):
        expr="CASE WHEN f.venue='home' AND f.round=3 THEN 3 ELSE 0 END"
        self.assertIsNone(venue_points_candidate('Which clubs have the most points at home?',statement(expr)))
        bad=statement("CASE WHEN f.venue='home' THEN 3 ELSE 0 END")
        self.assertIsNone(venue_points_candidate('Compare home and away points for each club',bad))
        self.assertIsNone(venue_points_candidate('How many games at home?',bad))

    def test_pipeline_repairs_direct_wrong_case(self):
        q='Which clubs earned the most points away?'
        bad=statement("CASE WHEN f.venue='away' THEN 3 WHEN f.outcome='D' THEN 1 ELSE 0 END")
        def planner(*a,**kw):return {'action':'answer_from_query','intent':'ranking','sql':bad},{'latency_ms':0}
        r=answer(q,planner=planner,reviewer=planner)
        self.assertEqual(r['rows'],independent('away')[:3])
        self.assertTrue(any(e['stage']=='verified_venue_points_truth_table' for e in r['review_evidence'] if 'stage' in e))
        self.assertEqual(r['semantic_warnings'],[])

    def test_review_cannot_replace_overall_with_wrong_scoring(self):
        q='Which clubs earned the most points at home?'
        overall='SELECT t.name AS team_name, s.points AS points FROM v_standings s JOIN team t ON t.team_id=s.team_id ORDER BY points DESC,t.name ASC'
        bad=statement("CASE WHEN f.venue='home' THEN 3 WHEN f.outcome='D' THEN 1 ELSE 0 END")
        def planner(*a,**kw):return {'action':'answer_from_query','intent':'ranking','sql':overall},{'latency_ms':0}
        def reviewer(*a,**kw):return {'action':'answer_from_query','intent':'ranking','sql':bad},{'latency_ms':0}
        r=answer(q,planner=planner,reviewer=reviewer)
        self.assertEqual(r['rows'],independent('home')[:3])
        self.assertNotIn(VENUE_POINTS_ISSUE,r['semantic_warnings'])
        self.assertTrue(any(e.get('decision')=='rejected' and e.get('candidate_sql')==bad for e in r['review_evidence']))
