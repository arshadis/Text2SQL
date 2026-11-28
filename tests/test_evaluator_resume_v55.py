"""Offline evaluator tests; mock transport only, never live evidence."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from scripts import evaluate_live as ev

class Response(io.BytesIO):
    status=200

class ResumeTests(unittest.TestCase):
    base='https://example.invalid'
    meta={'pipeline_sha256':'a'*64,'runtime_config_sha256':'b'*64,'provider_model':'test','provider_base_url':'https://example.invalid/v1'}
    cases=[{'id':f'q{i:02}','question_en':f'count {i}','expected_rows':[[i]]} for i in range(1,4)]
    def run_eval(self, root, calls, *, resume=False, retries=0, disconnect=False):
        def open_fake(req,timeout):
            if isinstance(req,str): return Response(json.dumps(self.meta).encode())
            q=json.loads(req.data)['question']; calls.append(q)
            if q=='count 2' and (disconnect or (retries and calls.count(q)==1)):
                raise URLError('DNS test')
            # q01 intentionally fails to verify resume never cherry-picks.
            n=int(q[-1]); return Response(json.dumps({'action':'answer_from_query','validation':'passed','dry_run':'ok','rows':[[0 if n==1 else n]]}).encode())
        argv=['evaluate_live.py',self.base,'--network-retries',str(retries)]+(['--resume'] if resume else [])
        with patch.object(ev,'ROOT',root),patch.object(ev,'CASES',self.cases),patch.object(ev,'urlopen',open_fake),patch.object(ev.time,'sleep'),patch('sys.argv',argv):
            return ev.main()
    def test_disconnect_resume_preserves_failure_and_retries_only_missing(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); calls=[]
            self.assertEqual(self.run_eval(root,calls,disconnect=True),2)
            self.assertEqual(calls,['count 1','count 2'])
            self.assertFalse((root/'reports/eval_report.json').exists())
            calls.clear()
            self.assertEqual(self.run_eval(root,calls,resume=True),1)
            self.assertEqual(calls,['count 2','count 3'])
            doc=json.loads((root/'reports/eval_report.json').read_text())
            self.assertEqual((doc['status'],doc['passed'],doc['completed']),('complete',2,3))
            self.assertFalse(doc['results'][0]['pass'])
    def test_network_retry_recovers(self):
        with tempfile.TemporaryDirectory() as d:
            calls=[]; self.assertEqual(self.run_eval(Path(d),calls,retries=1),1)
            self.assertEqual(calls,['count 1','count 2','count 2','count 3'])
    def test_changed_fingerprint_rejects_resume(self):
        doc={'url':self.base,'full_run':True,'total':3,'status':'in_progress','completed':0,'results':[],**self.meta}
        with self.assertRaises(ValueError):
            ev.resume_prefix(doc,self.base,{**self.meta,'pipeline_sha256':'c'*64},self.cases)
