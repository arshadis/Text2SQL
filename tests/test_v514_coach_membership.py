import unittest
from app.db import execute_readonly
from app.pipeline import answer
from app.relational_evidence import verified_relational_evidence
from test_v512_coach_grain import independent

QUESTION='List the clubs that changed coaches during the season.'
# Distinct wording from the benchmark; fixture is the full observation relation.
QUESTION='List clubs with changes of head coaches across the recorded season.'
BASE=(' FROM match_coach mc JOIN team t ON t.team_id=mc.team_id '
      'JOIN coach c ON c.coach_id=mc.coach_id JOIN "match" m ON m.match_id=mc.match_id')
LABELS='SELECT t.name AS team_name,c.name_fa AS coach_name'
AGG=LABELS+',MIN(m.round) AS first_round,MAX(m.round) AS last_round,COUNT(*) AS matches'+BASE+' GROUP BY mc.team_id,mc.coach_id'

class MembershipTests(unittest.TestCase):
    def run_pipeline(self,sql,q=QUESTION):
        def planner(*a,**kw):return {'action':'answer_from_query','intent':'listing','sql':sql},{'latency_ms':0}
        return answer(q,planner=planner,reviewer=planner)

    def test_unqualified_full_history(self):
        for query in [AGG+' ORDER BY t.name DESC,first_round DESC', LABELS.replace('SELECT','SELECT DISTINCT')+BASE,
                      'WITH history AS ('+AGG+') SELECT * FROM history ORDER BY team_name DESC',
                      AGG.replace('JOIN','INNER JOIN')+' ORDER BY 1 DESC,3 DESC']:
            with self.subTest(sql=query):
                self.assertGreater(len(execute_readonly(query)['rows']),len(independent()))
                actual=self.run_pipeline(query)
                self.assertEqual(actual['rows'],independent())
                self.assertTrue(any(x.get('kind')=='coach_change_membership' for x in actual['review_evidence']))

    def test_already_qualified_but_reverse_order(self):
        sql=AGG.replace(' GROUP BY',' WHERE mc.team_id IN (SELECT team_id FROM match_coach GROUP BY team_id HAVING COUNT(DISTINCT coach_id)>1) GROUP BY',1)+' ORDER BY t.name DESC,first_round DESC'
        self.assertEqual(self.run_pipeline(sql)['rows'],independent())

    def test_no_scope_invention(self):
        for question in ['List coaches and clubs','List clubs with changes of head coaches in week 9',
                         'Which coaches changed clubs during the season?', 'List clubs with changes of head coaches in Tehran',
                         'Show clubs with changes of head coaches ordered by newest change']:
            self.assertIsNone(verified_relational_evidence(question,AGG,execute_readonly(AGG),execute_readonly))

    def test_wrong_candidate_is_not_accepted(self):
        def corrupt(query):
            result=execute_readonly(query)
            if ' AS first_round' in query:result['rows'][0][-1]+=1
            return result
        self.assertIsNone(verified_relational_evidence(QUESTION,AGG,execute_readonly(AGG),corrupt))
