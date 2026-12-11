"""Optional live generation. Never called by the offline demo."""
import argparse, getpass, json, os, time, re, urllib.request, urllib.error
from pathlib import Path
from common import CONFIG, TASKS, schedule, prompt
p=argparse.ArgumentParser(); p.add_argument('--out',type=Path,required=True); p.add_argument('--reps',type=int,default=1); p.add_argument('--model',default=CONFIG['model']); p.add_argument('--base-url',default='https://api.freepay.space/v1'); a=p.parse_args()
if not 1<=a.reps<=10 or not a.base_url.startswith('https://'): p.error('reps 1..10, HTTPS only')
plan=schedule(a.reps); print(f'At most {len(plan)} paid requests; max_tokens={CONFIG["max_tokens"]}. No retries. Provider billing may differ.');
if input('Type YES to authorize paid requests: ')!='YES': raise SystemExit('Cancelled')
key=getpass.getpass('API key: '); proxy=getpass.getpass('HTTPS proxy (blank = direct): '); opener=urllib.request.build_opener(urllib.request.ProxyHandler({'https':proxy} if proxy else {})); a.out.mkdir(parents=True,exist_ok=False)
for rep,task,method in plan:
    name=f'{rep:02d}-{task}-{method}'; text=prompt(next(t for t in TASKS if t['id']==task),method); payload={'model':a.model,'messages':[{'role':'user','content':text}],'temperature':CONFIG['temperature'],'max_tokens':CONFIG['max_tokens']}; start=time.perf_counter(); result={'model_requested':a.model,'prompt':text,'parameters':{k:v for k,v in payload.items() if k!='messages'}}
    try:
        req=urllib.request.Request(a.base_url.rstrip('/')+'/chat/completions',data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}); data=json.loads(opener.open(req,timeout=CONFIG['timeout_seconds']).read()); content=data['choices'][0]['message']['content']; content=re.sub(r'^\s*```(?:html)?\s*|\s*```\s*$','',content.strip(),flags=re.I); (a.out/f'{name}.html').write_text(content); result.update(model_returned=data.get('model'),usage=data.get('usage'),total_tokens=(data.get('usage') or {}).get('total_tokens'),finish_reason=data['choices'][0].get('finish_reason'))
    except urllib.error.HTTPError as e: result['error']=f'HTTP {e.code}'
    except Exception as e: result['error']=type(e).__name__
    result['generation_ms']=round((time.perf_counter()-start)*1000,3); (a.out/f'{name}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)); print(name,result.get('error','OK'),flush=True)
    if result.get('error'): raise SystemExit('Stopped on error; no retry. Partial output retained.')
