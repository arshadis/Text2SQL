import unittest
from app.db import execute_readonly
from app.pipeline import answer
from app.report_layout import canonical_projection, same_projection
from app.relational_evidence import verified_relational_evidence

class ReportContract(unittest.TestCase):
    def test_outcome_subset_after_exposure_without_alias_dependency(self):
        for expr in ("SUM(outcome='scored')", "COUNT(CASE WHEN outcome='scored' THEN 1 END)", "SUM(CASE WHEN outcome='scored' THEN 1 ELSE 0 END)"):
            sql=f"SELECT {expr} AS first_measure, COUNT(*) AS second_measure FROM penalty WHERE minute<80"
            before=execute_readonly(sql)
            after=execute_readonly(canonical_projection(sql,before))
            self.assertEqual(after['columns'],['second_measure','first_measure'])
            self.assertTrue(same_projection(before,after))
    def test_complete_event_projection_and_timing_order(self):
        base=' FROM goal g JOIN player p ON p.player_id=g.player_id JOIN team s ON s.team_id=g.scorer_team_id JOIN team b ON b.team_id=g.team_id WHERE g.is_own_goal=1 AND g.minute<80'
        for fields in ('g.match_id,p.name_fa AS player_name,s.name AS own_club,b.name AS credited_team,g.added_time,g.minute', 'g.match_id,p.name_fa AS player_name,s.name AS own_club,b.name AS credited_team,g.minute', 'g.match_id,p.name_fa AS player_name,s.name AS own_club,b.name AS credited_team,g.minute,g.half,g.added_time'):
            sql='SELECT '+fields+base
            def planner(*args,**kwargs): return {'action':'answer_from_query','intent':'listing','sql':sql},{'latency_ms':0}
            r=answer('List own goals before minute 80 with scorer and benefited club',planner=planner,reviewer=planner)
            self.assertEqual(r['columns'],['match_id','player_name','own_club','credited_team','minute','added_time'])
            expected=execute_readonly('SELECT g.match_id,p.name_fa,s.name,b.name,g.minute,g.added_time'+base+' ORDER BY g.match_id,g.minute,g.added_time,g.goal_id')
            self.assertEqual(r['rows'],expected['rows'])
    def test_explicit_half_preserved(self):
        sql='SELECT g.match_id,p.name_fa AS player_name,b.name AS credited_team,g.half,g.minute FROM goal g JOIN player p ON p.player_id=g.player_id JOIN team b ON b.team_id=g.team_id WHERE g.is_own_goal=1 AND g.minute<80'
        result=verified_relational_evidence('List own goals before minute 80 with scorer, benefited club and half',sql,execute_readonly(sql),execute_readonly)
        self.assertIn('half',result[1]['columns'])
        self.assertIn('added_time',result[1]['columns'])
