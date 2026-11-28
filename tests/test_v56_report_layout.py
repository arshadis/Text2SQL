import unittest
from unittest.mock import patch
from urllib.error import URLError
from app.db import execute_readonly
from app.report_layout import (canonical_projection,same_projection,enrichment_hints,
                               shared_fixture_status_candidate,recorded_extra_projections)
from app.pipeline import answer
from scripts.probe_generalization import retry_network

class ReportLayout(unittest.TestCase):
    def test_generic_layout_preserves_actual_standings_facts(self):
        sql='SELECT points, team, won, played, goal_diff FROM v_standings ORDER BY won DESC, team ASC'
        before=execute_readonly(sql)
        changed=canonical_projection(sql,before)
        after=execute_readonly(changed)
        self.assertEqual(after['columns'],['team','played','points','won','goal_diff'])
        self.assertTrue(same_projection(before,after,ordered=True))
        self.assertEqual(len(after['rows']),len(before['rows']))

    def test_fixture_listing_does_not_move_date_before_labels(self):
        sql='SELECT m.match_date,h.name AS home_team,a.name AS away_team FROM "match" m JOIN team h ON m.home_team_id=h.team_id JOIN team a ON m.away_team_id=a.team_id WHERE m.round=3'
        before=execute_readonly(sql)
        after=execute_readonly(canonical_projection(sql,before))
        self.assertEqual(after['columns'],['home_team','away_team','match_date'])
        self.assertTrue(same_projection(before,after))

    def test_positional_sort_and_truncated_results_not_reordered(self):
        sql='SELECT points,team FROM v_standings ORDER BY 1 DESC'
        self.assertIsNone(canonical_projection(sql,execute_readonly(sql)))
        sql='SELECT points,team FROM v_standings'
        self.assertIsNone(canonical_projection(sql,{**execute_readonly(sql),'truncated':True}))

    def test_changed_values_or_rank_do_not_pass_verification(self):
        before={'columns':['player','score'],'rows':[['A',5],['B',4]]}
        self.assertFalse(same_projection(before,{'columns':['score','player'],'rows':[[6,'A'],[4,'B']]}))
        self.assertFalse(same_projection(before,{'columns':['score','player'],'rows':[[4,'B'],[5,'A']]},ordered=True))

    def test_status_filter_applies_to_both_fixture_orientations(self):
        sql="SELECT m.home_goals,m.away_goals FROM \"match\" m WHERE (m.home_team_id=1 AND m.away_team_id=2) OR (m.home_team_id=2 AND m.away_team_id=1) AND m.status='finished'"
        fixed=shared_fixture_status_candidate('What was the final score of the match between club 1 and club 2?',sql)
        self.assertIsNotNone(fixed)
        self.assertIn('WHERE ((',fixed)
        self.assertIsNone(shared_fixture_status_candidate('Show upcoming or finished fixtures',sql))
        self.assertEqual(execute_readonly(fixed)['validation'],'passed')

    def test_enrichment_preserves_person_totals_and_adds_recorded_club(self):
        sql='SELECT p.name_fa AS player_name,SUM(v.minutes_played) AS minutes FROM v_player_minutes v JOIN player p ON p.player_id=v.player_id GROUP BY p.player_id ORDER BY minutes DESC,player_name ASC LIMIT 2'
        richer='SELECT p.name_fa AS player_name,t.name AS club_name,SUM(v.minutes_played) AS minutes FROM v_player_minutes v JOIN player p ON p.player_id=v.player_id JOIN team t ON t.team_id=v.team_id GROUP BY p.player_id ORDER BY minutes DESC,player_name ASC LIMIT 2'
        question='Show top 2 players by minutes played'
        self.assertTrue(enrichment_hints(question,sql,execute_readonly(sql)))
        def planner(*args,**kwargs):return {'action':'answer_from_query','intent':'ranking','sql':sql},{'latency_ms':0}
        def reviewer(*args,**kwargs):
            value=richer if kwargs.get('feedback',{}).get('mode')=='verified_report_enrichment' else sql
            return {'action':'answer_from_query','intent':'ranking','sql':value},{'latency_ms':0}
        r=answer(question,planner=planner,reviewer=reviewer)
        self.assertIn('club_name',r['columns'])
        self.assertTrue(same_projection(execute_readonly(sql),r,ordered=True))
        self.assertTrue(any(x.get('stage')=='verified_report_enrichment' and x['decision']=='accepted' for x in r['review_evidence']))
        self.assertFalse(recorded_extra_projections("SELECT p.name_fa AS player_name,'Made up' AS club_name,SUM(v.minutes_played) AS minutes FROM v_player_minutes v JOIN player p ON p.player_id=v.player_id GROUP BY p.player_id",execute_readonly(sql),r))

    def test_retry_temporary_dns(self):
        with patch('scripts.probe_generalization.time.sleep'):
            with patch('scripts.probe_generalization.request',side_effect=[URLError('DNS'),{'ok':True}]) as call:
                self.assertEqual(retry_network(call,2),{'ok':True})
                self.assertEqual(call.call_count,2)
