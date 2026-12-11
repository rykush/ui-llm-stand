"""One paid request per scheduled item; no retries, no secret persistence."""
import argparse, getpass, json, os, re, threading, time, subprocess, shutil, urllib.parse
from pathlib import Path
from datetime import datetime, timezone
from common import CONFIG, TASKS, schedule, prompt

def utc(): return datetime.now(timezone.utc).isoformat()
def dump(p,x): p.write_text(json.dumps(x,ensure_ascii=False,indent=2))
def cpu():
    try:
        d=dict(line.split() for line in Path('/sys/fs/cgroup/cpu.stat').read_text().splitlines()); q,p=Path('/sys/fs/cgroup/cpu.max').read_text().split(); return int(d['usage_usec']),int(d.get('nr_throttled',0)),float(q)/float(p) if q!='max' else float(os.cpu_count() or 1)
    except (OSError,ValueError,KeyError): return None
class Sample:
    def __enter__(self):
        self.start=cpu(); self.t=time.monotonic(); self.samples=[]; self.stop=threading.Event()
        def loop():
            prev=self.start; t=self.t
            while not self.stop.wait(.25):
                now=cpu(); nt=time.monotonic()
                if prev and now: self.samples.append(100*(now[0]-prev[0])/1e6/(nt-t)/now[2])
                prev,t=now,nt
        self.thread=threading.Thread(target=loop,daemon=True); self.thread.start(); return self
    def __exit__(self,*args):
        self.stop.set(); self.thread.join(); end=cpu(); dt=time.monotonic()-self.t
        self.metrics={'cpu_mean_pct_of_quota':round(100*(end[0]-self.start[0])/1e6/dt/end[2],3) if end and self.start and dt else None,'cpu_peak_sample_pct_of_quota':round(max(self.samples),3) if self.samples else None,'cpu_sample_count':len(self.samples),'cpu_throttle_events':end[1]-self.start[1] if end and self.start else None}
def request(base,path,key,proxy,payload=None):
    # Same curl transport used in the successful PicoClaw setup probe.
    # Credentials are passed through stdin, not command arguments or logs.
    args={'url':base+path,'header':'Authorization: Bearer '+key,'proxy':proxy,'noproxy':'' if proxy else '*'}
    lines=[f'{k} = {json.dumps(v,ensure_ascii=True)}' for k,v in args.items()]
    if payload is not None:
        lines+=['header = "Content-Type: application/json"','data = '+json.dumps(json.dumps(payload,ensure_ascii=True))]
    r=subprocess.run(['curl','-q','--config','-','--silent','--max-time',str(CONFIG['timeout_seconds']),'--connect-timeout','15','--max-filesize','2000000','--write-out','\n%{http_code} %{http_connect}'],input='\n'.join(lines)+'\n',text=True,capture_output=True)
    body,_,status=r.stdout.rpartition('\n')
    try: http,connect=map(int,status.split())
    except ValueError: http=connect=0
    try: data=json.loads(body)
    except ValueError: data=None
    # Do not expose untrusted response bodies, which may contain secrets.
    msg=str(data.get('error',''))[:2000].lower() if isinstance(data,dict) else ''
    hint='security_policy' if 'security policy' in msg else 'none'
    return http,connect,r.returncode,data,hint

def main():
    p=argparse.ArgumentParser(); p.add_argument('--out',type=Path,required=True); p.add_argument('--reps',type=int,required=True); a=p.parse_args()
    if not 1<=a.reps<=10: p.error('reps 1..10')
    plan=schedule(a.reps); model=CONFIG['model']; base='https://api.freepay.space/v1'
    print(f'Freepay: {model}; {len(plan)} measured requests + 1 warm-up; <= {CONFIG["max_tokens"]} output tokens per request. No retries. Not a monetary hard limit.')
    if input('Confirm this request budget (YES): ')!='YES': raise SystemExit('Cancelled')
    key=getpass.getpass('Freepay API key: ').strip(); proxy=getpass.getpass('Permitted HTTP proxy URL (blank=direct): ').strip()
    if not key or any(c in key for c in '\r\n'): raise SystemExit('Missing or invalid key')
    if proxy:
        u=urllib.parse.urlsplit(proxy)
        if u.scheme!='http' or not u.hostname or not u.port or u.path not in ('','/') or u.query or u.fragment or any(c.isspace() for c in proxy): raise SystemExit('Use http://[user:password@]host:port')
    if not shutil.which('curl'): raise SystemExit('curl is not installed in generator image')
    print('Connection mode:', 'HTTP proxy' if proxy else 'direct',flush=True)
    http,connect,rc,data,hint=request(base,'/models',key,proxy)
    print(f'Preflight /models: HTTP {http}, proxy CONNECT {connect}, curl_exit {rc}, hint {hint}',flush=True)
    if rc or http!=200 or not isinstance(data,dict): raise SystemExit('Preflight failed; no completion requests sent.')
    ids={x.get('id') for x in data.get('data',[]) if isinstance(x,dict)}
    if model not in ids: raise SystemExit('Configured model absent from provider catalogue; no completion requests sent.')
    a.out.mkdir(parents=True,exist_ok=False)
    def generate(name,task,method):
        text=prompt(next(t for t in TASKS if t['id']==task),method); payload={'model':model,'messages':[{'role':'user','content':text}],'temperature':CONFIG['temperature'],'max_tokens':CONFIG['max_tokens']}
        r={'model_requested':model,'prompt':text,'parameters':{k:v for k,v in payload.items() if k!='messages'},'started_at':utc()}; start=time.perf_counter()
        with Sample() as sample:
            try:
                http,connect,rc,data,hint=request(base,'/chat/completions',key,proxy,payload)
                r.update(http_status=http,proxy_connect_status=connect,curl_exit=rc,connection_hint=hint)
                if rc or http!=200 or not isinstance(data,dict):
                    raise RuntimeError('transport')
                choice=data['choices'][0]; content=choice['message'].get('content'); usage=data.get('usage') or {}
                r.update(model_returned=data.get('model'),usage=usage,total_tokens=usage.get('total_tokens'),finish_reason=choice.get('finish_reason'),response_id=data.get('id'))
                if isinstance(content,str) and content.strip():
                    # Retain exact content; only strip optional outer Markdown fences for evaluation.
                    (a.out/f'{name}.txt').write_text(content)
                    content=re.sub(r'^\s*```(?:html)?\s*|\s*```\s*$','',content.strip(),flags=re.I)
                    (a.out/f'{name}.html').write_text(content)
                else: r['error']='empty_model_content'
                if r['finish_reason']=='length': r['error']='output_truncated'
            except Exception as e:
                r['error']=f"HTTP {r.get('http_status',0)}; CONNECT {r.get('proxy_connect_status',0)}; curl_exit {r.get('curl_exit','unknown')}; {r.get('connection_hint','none')}" if isinstance(e,RuntimeError) else type(e).__name__
                r['transport_failure']=True
        r.update(sample.metrics,generation_ms=round((time.perf_counter()-start)*1000,3),ended_at=utc())
        dump(a.out/f'{name}.json',r); print(name,r.get('error','OK'),r.get('total_tokens','unknown'),f'{r["generation_ms"]/1000:.1f}s',flush=True)
        return r
    warm=generate('warmup','counter','plain')
    if warm.get('error'): raise SystemExit('Warm-up failed; no measured requests sent.')
    for i,(rep,task,method) in enumerate(plan,1):
        print(f'[{i}/{len(plan)}]',end=' ',flush=True)
        r=generate(f'{rep:02d}-{task}-{method}',task,method)
        if r.get('transport_failure'): raise SystemExit('Transport failure; partial data retained, no automatic retry.')
    print('Generation complete. No further API requests.')
if __name__=='__main__': main()
