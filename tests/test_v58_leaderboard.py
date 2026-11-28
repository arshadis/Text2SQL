import unittest
from app.db import execute_readonly
from app.leaderboard import venue_scoped_standings, verified_rank_preview
from app.pipeline import answer
from app.semantic_checks import inspect

class Leaderboard(unittest.TestCase):
    def test_scoped_points_away_unseen(self):
        q='Which clubs earned the most points away?'
        sql='SELECT t.name AS club, s.points AS points FROM v_standings s JOIN team t ON t.team_id=s.team_id ORDER BY points DESC, club'
        candidate=venue_scoped_standings(q,sql)
        self.assertIn("f.venue='away'",candidate)
        rows=execute_readonly(candidate)
        self.assertFalse(any('home/away-only' in x for x in inspect(q,candidate,rows)))
        self.assertEqual(rows['rows'],execute_readonly("SELECT t.name, SUM(CASE v.outcome WHEN 'W' THEN 3 WHEN 'D' THEN 1 ELSE 0 END) AS points FROM v_team_match v JOIN team t ON t.team_id=v.team_id WHERE v.venue='away' GROUP BY t.team_id ORDER BY points DESC,t.name")['rows'])
        self.assertIsNone(venue_scoped_standings('Compare home and away points',sql))

    def test_long_club_preview_respects_explicit_and_complete(self):
        sql='SELECT team, played FROM v_standings ORDER BY played DESC,team ASC'
        data=execute_readonly(sql)
        candidate,actual,n=verified_rank_preview('Which teams played the most games?',sql,data,execute_readonly)
        self.assertEqual(n,3)
        self.assertEqual(actual['rows'],data['rows'][:n])
        for q in ('Top 6 teams by games played','List all teams ranked by games played','Rank the teams by most games played'):
            self.assertIsNone(verified_rank_preview(q,sql,data,execute_readonly))

    def test_short_rank_keeps_complete_table(self):
        sql='SELECT team, played FROM v_standings ORDER BY played DESC,team ASC LIMIT 9'
        self.assertIsNone(verified_rank_preview('Which teams played the most games?',sql,execute_readonly(sql),execute_readonly))

    def test_long_player_preview(self):
        sql='SELECT p.name_fa AS player_name,SUM(v.minutes_played) AS mins FROM v_player_minutes v JOIN player p ON p.player_id=v.player_id GROUP BY p.player_id ORDER BY mins DESC,player_name ASC'
        data=execute_readonly(sql)
        candidate,actual,n=verified_rank_preview('Which players have the most playing minutes?',sql,data,execute_readonly)
        self.assertEqual(n,5)
        self.assertEqual(actual['rows'],data['rows'][:5])

    def test_event_without_fixture_join_preserves_explicit_half(self):
        from app.relational_evidence import verified_relational_evidence
        sql='SELECT g.match_id,p.name_fa AS scorer,t.name AS credited_team,g.half,g.minute,g.added_time FROM goal g JOIN player p ON p.player_id=g.player_id JOIN team t ON t.team_id=g.team_id WHERE g.is_own_goal=1 AND g.minute<60'
        data=execute_readonly(sql)
        r=verified_relational_evidence('List all own goals before minute 60 with scorer, beneficiary and half',sql,data,execute_readonly)
        self.assertIsNotNone(r)
        self.assertIn('half',r[1]['columns']);self.assertIn('scorer_team',r[1]['columns'])
        self.assertEqual(r[1]['row_count'],data['row_count'])
        r=verified_relational_evidence('List all own goals before minute 60 with scorer and beneficiary',sql,data,execute_readonly)
        self.assertNotIn('half',r[1]['columns'])

    def test_pipeline_explains_preview(self):
        sql='SELECT team, played FROM v_standings ORDER BY played DESC,team ASC'
        def planner(*args,**kwargs):return {'action':'answer_from_query','intent':'ranking','sql':sql},{'latency_ms':0}
        r=answer('Which teams played the most games?',planner=planner,reviewer=planner)
        self.assertEqual(r['row_count'],3)
        self.assertIn('پیش‌نمایش',r['answer']);self.assertNotIn('جدول کامل شامل',r['answer'])
