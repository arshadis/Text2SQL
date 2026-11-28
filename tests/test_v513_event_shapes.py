import unittest
from app.db import execute_readonly
from app.pipeline import answer
from app.relational_evidence import verified_relational_evidence

QUESTION = 'Show all own goals with match, scorer and credited club.'
BASE = (' FROM goal g JOIN match m ON g.match_id=m.match_id'
        ' JOIN player p ON g.player_id=p.player_id'
        ' JOIN team t ON t.team_id=g.team_id WHERE g.is_own_goal=1')
FIELDS = ('SELECT g.match_id,m.round,m.match_date,p.name_fa AS scorer_name,'
          't.name AS credited_team_name,g.minute,g.added_time')
COLS = ['match_id','scorer_name','scorer_team','credited_team_name','minute','added_time']
# Independent schema-derived comparison of observation identity and FK roles.
RAW = ('SELECT g.match_id,p.name_fa,s.name,t.name,g.minute,g.added_time'
       ' FROM goal g JOIN player p ON p.player_id=g.player_id'
       ' JOIN team s ON s.team_id=g.scorer_team_id JOIN team t ON t.team_id=g.team_id'
       ' WHERE g.is_own_goal=1')
ORDER = ' ORDER BY g.match_id,g.minute,g.added_time,g.goal_id'

class EventSQLShapes(unittest.TestCase):
    def run_pipeline(self,sql,q=QUESTION):
        def planner(*args,**kwargs):
            return {'action':'answer_from_query','intent':'listing','sql':sql},{'latency_ms':0}
        return answer(q,planner=planner,reviewer=planner)

    def assert_report(self,sql):
        report=self.run_pipeline(sql)
        self.assertEqual(report['columns'],COLS)
        self.assertEqual(report['rows'],execute_readonly(RAW+ORDER)['rows'])
        self.assertEqual(report['result_normalization'],'verified_relational_evidence')

    def test_equivalent_join_spellings_and_order_forms(self):
        for join in ('JOIN','INNER JOIN','LEFT JOIN','LEFT OUTER JOIN'):
            for order in ('',' ORDER BY m.round,g.minute+g.added_time',' ORDER BY 1,6',' ORDER BY m.round DESC,g.minute ASC'):
                with self.subTest(join=join,order=order):
                    self.assert_report(FIELDS+BASE.replace('JOIN',join)+order)

    def test_quoted_and_parenthesized_foreign_keys(self):
        sql=(FIELDS.replace('g.match_id','"g"."match_id"') + BASE.replace('JOIN match m ON g.match_id=m.match_id', 'INNER JOIN "match" AS m ON (g.match_id = m.match_id)'))
        self.assert_report(sql+' ORDER BY (g.minute + g.added_time)')

    def test_unqualified_and_distinct_projections(self):
        sql=FIELDS.replace('SELECT','SELECT DISTINCT').replace('m.round,m.match_date','round,match_date').replace('g.minute,g.added_time','minute,added_time')+BASE
        self.assert_report(sql)

    def test_filter_retained(self):
        sql=FIELDS+BASE+' AND g.minute<80 ORDER BY m.round,g.minute+g.added_time'
        got=self.run_pipeline(sql,'List own goals before minute 80 with scorer and benefited club')
        self.assertEqual(got['rows'],execute_readonly(RAW+' AND g.minute<80'+ORDER)['rows'])
        self.assertIn('g.minute<80',got['sql'])

    def test_explicit_sort_and_limit_are_not_discarded(self):
        for q,sql in [(QUESTION+' Sort by latest minute.',FIELDS+BASE+' ORDER BY g.minute DESC'),(QUESTION,FIELDS+BASE+' ORDER BY g.minute LIMIT 2')]:
            with self.subTest(q=q,sql=sql):
                self.assertIsNone(verified_relational_evidence(q,sql,execute_readonly(sql),execute_readonly))

    def test_false_event_flag_not_accepted(self):
        sql=FIELDS+BASE+' OR g.is_own_goal=0 AND g.goal_id=(SELECT MIN(goal_id) FROM goal WHERE is_own_goal=0)'
        self.assertIsNone(verified_relational_evidence(QUESTION,sql,execute_readonly(sql),execute_readonly))
