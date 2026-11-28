"""Offline diagnosis ONLY. Replay saved SELECTs against original DB.
No API requests, no writing to live reports, no score or benchmark in inference.
"""
from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.db import execute_readonly
from app.relational_evidence import verified_relational_evidence
from app.report_layout import canonical_projection,same_projection
from app.semantic_checks import inspect
from app.contract import infer_contract
from app.source_fingerprint import pipeline_sha256
from scripts.evaluate_live import CASES,score

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('report',help='Historical eval_report.json')
    p.add_argument('--output',default='reports/offline_replay_v57.json')
    args=p.parse_args()
    r=json.loads(Path(args.report).read_text(encoding='utf8'))
    if r.get('status')!='complete' or [x['id'] for x in r['results']]!=[x['id'] for x in CASES]:p.error('A complete original report is required')
    results=[]
    for old,case in zip(r['results'],CASES):
        if not old.get('sql'):
            results.append({'id':old['id'],'kind':'historical_only_no_query','historical_pass':old['pass'],'replay_pass':None})
            continue
        question=old['question']; sql=old['sql'];data=execute_readonly(sql);kind='unchanged'
        changed=verified_relational_evidence(question,sql,data,execute_readonly)
        if changed:
            candidate,observed,tag=changed
            if not set(inspect(question,candidate,observed))-set(inspect(question,sql,data)):
                sql,data,kind=candidate,observed,tag
        # Same final layout verification as the production pipeline.
        candidate=canonical_projection(sql,data,question)
        if candidate:
            observed=execute_readonly(candidate)
            if set(observed['columns'])==set(data['columns']) and same_projection(data,observed,ordered=infer_contract(question).ordered) and not set(inspect(question,candidate,observed))-set(inspect(question,sql,data)):
                sql,data=candidate,observed
        passed,reason=score(case,{**data,'action':'answer_from_query'})
        expected=case['expected_rows']; prefix=data['rows'][:len(expected)]==expected
        results.append({'id':old['id'],'kind':kind,'historical_pass':old['pass'],'replay_pass':passed,'expected_row_count':len(expected),'observed_row_count':data['row_count'],'expected_prefix_matches':prefix,'truncated':data['truncated'],'columns':data['columns'],'sql':sql,'reason':reason})
    replayed=[x for x in results if x['replay_pass'] is not None]
    doc={'evidence_type':'OFFLINE_REPLAY_NOT_LIVE_EVALUATION','historical_pipeline_sha256':r['pipeline_sha256'],'local_pipeline_sha256':pipeline_sha256(),'historical_live_passed':r['passed'],'replayed_queries':len(replayed),'replayed_exact_matches':sum(x['replay_pass'] for x in replayed),'results':results}
    out=Path(args.output)
    if out.name in ('eval_report.json','eval_report.md','traces.json','generalization_probe.json'):p.error('Use a separate offline output filename')
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('OFFLINE only:',doc['replayed_exact_matches'],'/',len(replayed),'saved SQL queries matched; refusal cases not replayed')
    for x in results: print(x['id'],x['kind'],x['replay_pass'],x.get('observed_row_count'),x.get('expected_prefix_matches'))
if __name__=='__main__':main()
