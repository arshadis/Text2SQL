import unittest
from app.db import execute_readonly
from app.pipeline import answer
from app.relational_evidence import verified_relational_evidence

QUESTION='Which clubs changed head coaches during the season, and who were the coaches?'
BASE=('SELECT t.name AS team_name, c.name_fa AS coach_name '
      'FROM match_coach mc JOIN team t ON mc.team_id = t.team_id '
      'JOIN coach c ON mc.coach_id = c.coach_id')
GROUP=' GROUP BY mc.team_id HAVING COUNT(DISTINCT mc.coach_id) > 1'
SQL=BASE+GROUP


def independent(max_round=None):
    out=[]
    for team_id,name in execute_readonly('SELECT team_id,name FROM team')['rows']:
        query=('SELECT c.name_fa,mc.coach_id,m.round,mc.match_id FROM match_coach mc '
               'JOIN coach c ON c.coach_id=mc.coach_id JOIN match m ON m.match_id=mc.match_id '
               f'WHERE mc.team_id={team_id}')
        if max_round is not None:query+=f' AND m.round<={max_round}'
        raw=execute_readonly(query)
        assert not raw['truncated']
        coaches={}
        for coach,cid,rnd,mid in raw['rows']:
            coaches.setdefault((cid,coach),[]).append((rnd,mid))
        if len(coaches)>1:
            out.extend([name,coach,min(r for r,_ in games),max(r for r,_ in games),len({m for _,m in games})]
                       for (_,coach),games in coaches.items())
    return sorted(out,key=lambda r:(r[0],r[2],r[1]))


class CoachGrainTests(unittest.TestCase):
    def test_pipeline_recovers_all_coaches(self):
        def planner(*a,**kw):return {'action':'answer_from_query','intent':'listing','sql':SQL},{'latency_ms':0}
        r=answer(QUESTION,planner=planner,reviewer=planner)
        self.assertEqual(r['rows'],independent())
        self.assertEqual(r['columns'],['team_name','coach_name','first_round','last_round','matches'])
        self.assertTrue(any(x.get('kind')=='coach_observation_grain' for x in r['review_evidence']))

    def test_preserves_filtered_observation_scope(self):
        sql=BASE+' JOIN match m ON m.match_id=mc.match_id WHERE m.round<=9'+GROUP
        result=verified_relational_evidence('Which clubs changed coaches through week 9?',sql,execute_readonly(sql),execute_readonly)
        self.assertIsNotNone(result)
        self.assertEqual(result[1]['rows'],independent(9))
        self.assertTrue(all(r[3]<=9 for r in result[1]['rows']))

    def test_does_not_change_other_questions_or_limits(self):
        for question,sql in [('List club and coach names',SQL),(QUESTION,SQL+' LIMIT 2'),(QUESTION,SQL.replace('> 1','> 2'))]:
            with self.subTest(question=question,sql=sql):
                self.assertIsNone(verified_relational_evidence(question,sql,execute_readonly(sql),execute_readonly))

    def test_rejects_incorrect_candidate_values(self):
        def corrupt(sql):
            r=execute_readonly(sql)
            if ' AS first_round' in sql:r['rows'][0][-1]+=1
            return r
        self.assertIsNone(verified_relational_evidence(QUESTION,SQL,execute_readonly(SQL),corrupt))

    def test_rejects_incomplete_candidate(self):
        def corrupt(sql):
            r=execute_readonly(sql)
            if ' AS first_round' in sql:r['rows'].pop()
            return r
        self.assertIsNone(verified_relational_evidence(QUESTION,SQL,execute_readonly(SQL),corrupt))
