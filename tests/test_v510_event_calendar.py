import unittest
from app.db import execute_readonly
from app.pipeline import answer
from app.relational_evidence import verified_relational_evidence

BASE = (' FROM goal g JOIN match m ON g.match_id = m.match_id'
        ' JOIN player p ON g.player_id = p.player_id'
        ' JOIN team t ON g.team_id = t.team_id WHERE g.is_own_goal = 1')
SQL = ('SELECT g.minute, g.added_time, g.half, p.name_fa AS scorer_name,'
       ' t.name AS credited_team_name, m.round, m.match_date_jalali' + BASE)
EXPECTED = ('SELECT g.match_id, p.name_fa AS scorer_name, s.name AS scorer_team,'
            ' t.name AS credited_team_name, g.minute, g.added_time'
            + BASE.replace(' WHERE', ' JOIN team s ON s.team_id = g.scorer_team_id WHERE'))
ORDER = ' ORDER BY g.match_id, g.minute, g.added_time, g.goal_id'

class EventCalendarContract(unittest.TestCase):
    def test_calendar_metadata_not_requested_full_pipeline(self):
        def planner(*args, **kwargs):
            return {'action': 'answer_from_query', 'intent': 'listing', 'sql': SQL}, {'latency_ms': 0}
        r = answer('List all own goals: match, scorer, and which team benefited.', planner=planner, reviewer=planner)
        expected = execute_readonly(EXPECTED + ORDER)
        self.assertEqual(r['columns'], expected['columns'])
        self.assertEqual(r['rows'], expected['rows'])
        self.assertEqual(r['row_count'], 8)
        self.assertNotIn('match_date_jalali', r['sql'])

    def test_explicit_calendar_metadata_preserved(self):
        sql = SQL.replace('m.round, m.match_date_jalali', 'm.match_date, m.match_date_jalali')
        for q in ('Show own goals with scorer, benefited club and dates', 'List own goals with scorer and benefited club and تاریخ شمسی'):
            with self.subTest(q=q):
                result = verified_relational_evidence(q, sql, execute_readonly(sql), execute_readonly)
                self.assertIsNotNone(result)
                self.assertIn('match_date', result[1]['columns'])
                self.assertIn('match_date_jalali', result[1]['columns'])

    def test_filter_preserved_even_if_calendar_not_projected(self):
        condition = " AND m.match_date_jalali >= '1405/06/01'"
        sql = SQL + condition
        result = verified_relational_evidence('List own goals with scorer and benefited club', sql, execute_readonly(sql), execute_readonly)
        self.assertIsNotNone(result)
        self.assertIn(condition.strip(), result[0])
        self.assertNotIn('match_date_jalali', result[1]['columns'])
        self.assertEqual(result[1]['rows'], execute_readonly(EXPECTED + condition + ORDER)['rows'])
