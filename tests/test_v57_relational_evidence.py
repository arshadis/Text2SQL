import unittest
from app.db import execute_readonly
from app.relational_evidence import verified_relational_evidence
from app.report_layout import same_projection
from app.pipeline import answer

class RelationalEvidence(unittest.TestCase):
    def apply(self,q,sql):
        data=execute_readonly(sql)
        changed=verified_relational_evidence(q,sql,data,execute_readonly)
        self.assertIsNotNone(changed)
        return data,changed

    def test_event_roles_on_filtered_unseen_question(self):
        sql='SELECT m.round,m.match_date,p.name_fa AS player_name,b.name AS benefited_team,g.minute,g.added_time FROM goal g JOIN "match" m ON m.match_id=g.match_id JOIN player p ON p.player_id=g.player_id JOIN team b ON b.team_id=g.team_id WHERE g.is_own_goal=1 AND m.round<=4'
        before,(candidate,after,kind)=self.apply('List all own goals in the first four rounds, with scorer and benefited club',sql)
        self.assertEqual(kind,'event_key_and_roles')
        self.assertIn('scorer_team',after['columns']); self.assertIn('match_id',after['columns'])
        self.assertIn('round',after['columns']);self.assertIn('m.round<=4',candidate)
        self.assertTrue(same_projection(before,after))
        self.assertEqual(before['row_count'],after['row_count'])
        self.assertNotEqual(after['rows'][0][after['columns'].index('scorer_team')],after['rows'][0][after['columns'].index('benefited_team')])

    def test_staff_observation_evidence_preserves_selection(self):
        sql='SELECT DISTINCT c.name_fa AS coach_name,t.name AS team_name FROM match_coach mc JOIN coach c ON c.coach_id=mc.coach_id JOIN team t ON t.team_id=mc.team_id WHERE mc.team_id=1'
        before,(candidate,after,kind)=self.apply('Show coach changes for club 1 across the season',sql)
        self.assertTrue(same_projection(before,after))
        self.assertEqual(after['columns'],['team_name','coach_name','first_round','last_round','matches'])
        self.assertIn('mc.team_id=1',candidate)
        self.assertTrue(all(row[2]<=row[3] and row[4]>0 for row in after['rows']))

    def test_rank_does_not_invent_new_limit_or_change_measure(self):
        sql='SELECT p.name_fa AS player_name,AVG(v.minutes_played) AS avg_minutes FROM v_player_minutes v JOIN player p ON v.player_id=p.player_id WHERE v.minutes_played>0 GROUP BY v.player_id ORDER BY avg_minutes DESC,player_name ASC LIMIT 7'
        before,(candidate,after,kind)=self.apply('Top 7 players by average minutes played',sql)
        self.assertTrue(same_projection(before,after,ordered=True))
        self.assertIn('LIMIT 7',candidate)
        self.assertIn('club_name',after['columns'])

    def test_no_enrichment_for_non_rank_and_unsafe_shapes(self):
        sql='SELECT p.name_fa AS player_name,SUM(v.minutes_played) AS mins FROM v_player_minutes v JOIN player p ON p.player_id=v.player_id GROUP BY p.player_id ORDER BY mins DESC,player_name LIMIT 5'
        data=execute_readonly(sql)
        self.assertIsNone(verified_relational_evidence('Show player names and minutes',sql,data,execute_readonly))
        positional=sql.replace('ORDER BY mins DESC,player_name','ORDER BY 2 DESC,1')
        self.assertIsNone(verified_relational_evidence('Top 5 players by minutes played',positional,execute_readonly(positional),execute_readonly))

    def test_pipeline_evidence_when_planner_does_not_enrich(self):
        sql='SELECT p.name_fa AS player_name,SUM(v.minutes_played) AS mins FROM v_player_minutes v JOIN player p ON p.player_id=v.player_id GROUP BY p.player_id ORDER BY mins DESC,player_name LIMIT 4'
        def planner(*a,**k):return {'action':'answer_from_query','intent':'ranking','sql':sql},{'latency_ms':0}
        r=answer('Top 4 players by minutes played',planner=planner,reviewer=planner)
        self.assertIn('club_name',r['columns'])
        self.assertTrue(any(x.get('stage')=='verified_relational_evidence' for x in r['review_evidence']))
        self.assertTrue(same_projection(execute_readonly(sql),r,ordered=True))

    def test_verifier_rejects_changed_rank_values(self):
        sql='SELECT p.name_fa AS player_name,SUM(v.minutes_played) AS mins FROM v_player_minutes v JOIN player p ON p.player_id=v.player_id GROUP BY p.player_id ORDER BY mins DESC,player_name LIMIT 4'
        data=execute_readonly(sql)
        def runner(s):
            v=execute_readonly(s);v['rows'][0][-1]+=1;return v
        self.assertIsNone(verified_relational_evidence('Top 4 players by minutes played',sql,data,runner))

    def test_truncated_summary_does_not_claim_complete_result(self):
        from app.narrative import summarize
        out=summarize({'columns':['person','minutes'],'rows':[['A',5],['B',4]],'row_count':2,'truncated':True})
        self.assertIn('نتیجه کامل نیست',out)
        self.assertNotIn('جدول کامل شامل',out)
