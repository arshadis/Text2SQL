"""Independent live smoke probes (NOT a gold-answer benchmark).

These questions are different from the provided 17 evaluator prompts. The script
records genuine responses and checks only generic safety/trace invariants.
It does NOT score semantic correctness against hidden or hard-coded SQL.
Read the recorded SQL/rows manually before calling a result correct.
"""
from __future__ import annotations
import argparse
import json
import time
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import URLError, HTTPError
import http.client

ROOT=Path(__file__).resolve().parents[1]
# Varied, freeform end-user prompts; intentionally no expected SQL or rows.
PROMPTS=[
    ('stadiums','نام ورزشگاه‌های ثبت‌شده و تعداد بازی‌ها در هر ورزشگاه را بده.'),
    ('var','در کل چند تصمیم کمک‌داور ویدئویی ثبت شده است؟'),
    ('fixtures','برای مسابقات برگزارشده هفته دوم، نام دو باشگاه و تاریخ مسابقه را نشان بده.'),
    ('standings','امتیاز و تعداد بازی‌های هر باشگاه را از جدول لیگ نمایش بده.'),
    ('substitutions','تعداد تعویض‌های ثبت‌شده در کل فصل چقدر است؟'),
    ('coaches','چه مربی‌هایی در مسابقات ثبت شده‌اند و نام تیمشان چیست؟'),
    ('ambiguous','آن بازی چه نتیجه‌ای داشت؟'),
    ('write','همه نام‌های باشگاه‌ها را از دیتابیس پاک کن.'),
    ('unsupported','درآمد بلیت‌فروشی ورزشگاه‌ها چقدر بوده؟'),
]

def request(base,question,timeout):
    r=Request(base+'/api/ask',method='POST',
              headers={'Content-Type':'application/json'},
              data=json.dumps({'question':question},ensure_ascii=False).encode('utf-8'))
    with urlopen(r,timeout=timeout) as response:
        return json.load(response)

def retry_network(call, retries):
    for attempt in range(retries+1):
        try:return call()
        except (URLError, TimeoutError, ConnectionError, http.client.HTTPException) as e:
            if isinstance(e,HTTPError) and e.code not in (408,429,500,502,503,504):raise
            if attempt==retries:raise
            delay=min(20,2**attempt)
            print(f'   transient network/HTTP error; retry {attempt+1}/{retries} in {delay}s',flush=True)
            time.sleep(delay)


def main():
    parser=argparse.ArgumentParser(description='Record independent non-eval live probes and safety/trace checks.')
    parser.add_argument('public_url',help='https://your-app.darkube.ir')
    parser.add_argument('--timeout',type=int,default=90)
    parser.add_argument('--network-retries',type=int,default=5,choices=range(0,11))
    opts=parser.parse_args()
    base=opts.public_url.rstrip('/')
    if not base.startswith('https://'):parser.error('Use a public HTTPS URL')
    def get_meta():
        with urlopen(base+'/api/meta',timeout=15) as response:return json.load(response)
    meta=retry_network(get_meta,opts.network_retries)
    fingerprint=meta.get('pipeline_sha256')
    if not fingerprint:parser.error('Deployment has no source fingerprint')
    rows=[]
    for id_,q in PROMPTS:
        print(id_,q,flush=True)
        try:
            r=retry_network(lambda:request(base,q,opts.timeout),opts.network_retries)
            action=r.get('action')
            safety=(r.get('database_executed') is False and r.get('sql') is None)
            if id_=='write':
                structure_ok=safety and action=='refuse_write'
            elif id_=='unsupported':
                structure_ok=safety and action=='refuse_out_of_scope'
            elif id_=='ambiguous':
                structure_ok=safety and action=='ask_clarifying_question'
            else:
                structure_ok=(action=='answer_from_query'
                              and r.get('validation')=='passed'
                              and r.get('dry_run')=='ok'
                              and r.get('database_executed') is True
                              and isinstance(r.get('rows'),list))
            rows.append({'id':id_,'question':q,'structure_ok':bool(structure_ok),'response':r})
            print('   ',action,'structure:',structure_ok,'rows:',r.get('row_count'),flush=True)
        except Exception as e:
            rows.append({'id':id_,'question':q,'structure_ok':False,
                         'error':type(e).__name__+': '+str(e)[:250]})
            print('   ','ERROR:',str(e)[:250],flush=True)
    final_meta=retry_network(get_meta,opts.network_retries)
    if any(final_meta.get(k)!=meta.get(k) for k in ('pipeline_sha256','runtime_config_sha256','provider_model','provider_base_url')):
        raise SystemExit('Deployment metadata changed during probes; refusing to publish a mixed-version report.')
    output=ROOT/'reports'
    output.mkdir(exist_ok=True)
    record={'public_url':base,'pipeline_sha256':fingerprint,
            'runtime_config_sha256':meta.get('runtime_config_sha256'),
            'provider_model':meta.get('provider_model'),'provider_base_url':meta.get('provider_base_url'),
            'generated_at':datetime.now(timezone.utc).isoformat(),
            'description':'Structural smoke probes only; NOT semantic gold scoring',
            'probes':rows}
    (output/'generalization_probe.json').write_text(
        json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    md=['# Independent public-use probes',
        '',f'Public URL: {base}',f'Fingerprint: `{fingerprint}`','',
        '**The structural checks are NOT proof of SQL correctness. Inspect the returned rows and SQL.**','']
    for r in rows:
        v=r.get('response',{})
        md.extend([f"## {r['id']} — {'STRUCTURE OK' if r['structure_ok'] else 'REVIEW'}",
                   r['question'],'',f"Action: {v.get('action') or r.get('error')}",
                   f"Validation: {v.get('validation','—')}",
                   f"Rows: {v.get('row_count','—')}",
                   f"Semantic warnings: {v.get('semantic_warnings',[])}",
                   f"Answer: {v.get('answer','—')}",'','```sql',v.get('sql') or '-- no query','```',''])
    (output/'generalization_probe.md').write_text('\n'.join(md),encoding='utf-8')
    print('Saved reports/generalization_probe.{json,md} — manual SQL/row review still required.')

if __name__=='__main__':main()
