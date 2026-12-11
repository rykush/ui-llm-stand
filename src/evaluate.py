import argparse, csv, html, json, os, platform, statistics, time, subprocess, importlib.metadata
from datetime import datetime, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from common import ROOT, CONFIG, TASKS, schedule, sha

def tests(page, task):
    def button(name): return page.get_by_role('button',name=name,exact=True)
    if task=='counter':
        v=page.locator('#value'); return [lambda: expect(v).to_have_text('0'),lambda: (button('Plus').click(),button('Plus').click(),expect(v).to_have_text('2')),lambda: (button('Plus').click(),button('Reset').click(),expect(v).to_have_text('0'))]
    if task=='toggle':
        p=page.locator('#panel'); return [lambda: (expect(p).to_have_count(1),expect(p).to_be_hidden()),lambda: (button('Toggle').click(),expect(p).to_be_visible(),expect(p).to_have_text('Details')),lambda: (button('Toggle').click(),button('Toggle').click(),expect(p).to_be_hidden())]
    i=page.get_by_label('Item',exact=True); items=page.locator('#items li')
    return [lambda: (expect(page.locator('#items')).to_have_count(1),expect(items).to_have_count(0)),lambda: (i.fill('Alpha'),button('Add').click(),expect(items).to_have_text(['Alpha']),expect(i).to_have_value('')),lambda: (button('Add').click(),expect(items).to_have_count(0))]

def check(browser, code, task):
    outcomes=[]; start=time.perf_counter()
    for n in range(3):
        ctx=browser.new_context(viewport=CONFIG['viewport'], service_workers='block'); ctx.route('**/*',lambda route: route.abort()); page=ctx.new_page(); page.set_default_timeout(CONFIG['browser_timeout_ms']); errors=[]; page.on('pageerror',lambda e: errors.append(str(e)))
        try:
            page.set_content(code,wait_until='domcontentloaded',timeout=CONFIG['browser_timeout_ms']); tests(page,task)[n](); outcomes.append({'test':n+1,'passed':not errors,'detail':'; '.join(errors)[:300]})
        except Exception as e: outcomes.append({'test':n+1,'passed':False,'detail':str(e)[:300]})
        finally: ctx.close()
    return outcomes,round((time.perf_counter()-start)*1000,3)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['calibration','live'],default='calibration'); p.add_argument('--reps',type=int,default=5); p.add_argument('--input',type=Path); p.add_argument('--out',type=Path,required=True); a=p.parse_args()
    if not 1<=a.reps<=10: p.error('reps: 1..10')
    if a.mode=='live' and not a.input: p.error('--input required')
    if a.mode=='live':
        missing=[f'{r:02d}-{t}-{m}' for r,t,m in schedule(a.reps) if not (a.input/f'{r:02d}-{t}-{m}.json').exists()]
        if missing: p.error('incomplete input plan; no inference on partial data: '+', '.join(missing))
    a.out.mkdir(parents=True,exist_ok=False); raw=[]
    expect.set_options(timeout=CONFIG['browser_timeout_ms'])
    with sync_playwright() as pw:
        opts={'headless':True}; executable=os.getenv('CHROMIUM_PATH');
        if executable: opts['executable_path']=executable
        b=pw.chromium.launch(**opts); version=b.version
        # Warm-up excluded from measurements; negative and positive controls on all tasks.
        check(b,(ROOT/'fixtures/counter.html').read_text(),'counter')
        calibration=[]
        for task in TASKS:
            for label,filename in [('positive',task['id']),('negative','negative')]:
                checks,_=check(b,(ROOT/f'fixtures/{filename}.html').read_text(),task['id']); score=sum(x['passed'] for x in checks); expected=3 if label=='positive' else 0; calibration.append({'task':task['id'],'control':label,'score':score,'expected':expected}); assert score==expected,(task['id'],label,score)
        (a.out/'controls.json').write_text(json.dumps(calibration,indent=2))
        for index,(rep,task,method) in enumerate(schedule(a.reps),1):
            started=datetime.now(timezone.utc).isoformat(); name=f'{rep:02d}-{task}-{method}'; path=ROOT/f'fixtures/{task}.html' if a.mode=='calibration' else a.input/f'{name}.html'; gen={}
            if a.mode=='live': gen=json.loads((a.input/f'{name}.json').read_text())
            checks,ms=check(b,path.read_text(),task) if path.exists() else ([{'test':j,'passed':False,'detail':'missing generated output'} for j in range(1,4)],0)
            n=sum(c['passed'] for c in checks); row={'order':index,'rep':rep,'task':task,'method':method,'passed':n,'total':3,'score_pct':round(100*n/3,6),'all_pass':int(n==3),'eval_ms':ms,'generation_ms':gen.get('generation_ms'),'tokens':gen.get('total_tokens'),'generation_error':gen.get('error',''),'sha256':sha(path) if path.exists() else None,'checks':checks,'generation_metadata':gen,'started_at':started,'ended_at':datetime.now(timezone.utc).isoformat()}; raw.append(row); (a.out/'raw.partial.jsonl').open('a').write(json.dumps(row,ensure_ascii=False)+'\n'); print(f'{index:02d} {name:26} {n}/3 {ms:.0f} ms',flush=True)
        b.close()
    (a.out/'raw.jsonl').write_text('\n'.join(json.dumps(r,ensure_ascii=False) for r in raw)+'\n')
    with (a.out/'results.csv').open('w',newline='') as f:
        keys=[k for k in raw[0] if k not in ('checks','generation_metadata')]; w=csv.DictWriter(f,fieldnames=keys); w.writeheader(); w.writerows({k:r[k] for k in keys} for r in raw)
    blocks={m:[statistics.mean(r['score_pct'] for r in raw if r['rep']==i and r['method']==m) for i in range(1,a.reps+1)] for m in CONFIG['methods']}; diffs=[y-x for x,y in zip(blocks['plain'],blocks['structured'])]; mean=statistics.mean(diffs)
    # exact paired sign-flip test and bootstrap CI over whole blocks, not individual assertions
    import itertools,random
    pval=sum(sum(d*s for d,s in zip(diffs,signs))/len(diffs)>=mean-1e-10 for signs in itertools.product([-1,1],repeat=len(diffs)))/2**len(diffs)
    rng=random.Random(CONFIG['seed']); boot=sorted(statistics.mean(rng.choices(diffs,k=len(diffs))) for _ in range(10000)); ci=[boot[249],boot[9749]]
    summary={'mode':a.mode,'runs':len(raw),'repetitions':a.reps,'mean_scores':{m:statistics.mean(v) for m,v in blocks.items()},'delta_pp':mean,'bootstrap_95_ci_pp':ci,'one_sided_sign_flip_p':pval,'generation_errors':sum(bool(r['generation_error']) for r in raw),'api_tokens':0 if a.mode=='calibration' else sum(r['tokens'] or 0 for r in raw),'note':'A/A on identical reference HTML, not model results' if a.mode=='calibration' else 'fixed dataset; block-level paired analysis'}
    (a.out/'summary.json').write_text(json.dumps(summary,indent=2));
    try: git=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True,stderr=subprocess.DEVNULL).strip()
    except Exception: git=None
    manifest={'utc':datetime.now(timezone.utc).isoformat(),'python':platform.python_version(),'os':platform.platform(),'browser':version,'playwright':importlib.metadata.version('playwright'),'git':git,'config':CONFIG,'mode':a.mode,'sha256':{str(x.relative_to(ROOT)):sha(x) for x in sorted([* (ROOT/'data').glob('*.json'),*(ROOT/'src').glob('*.py'),*(ROOT/'fixtures').glob('*.html')])}}; (a.out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    title='A/A: калибровка (без LLM)' if a.mode=='calibration' else 'Эксперимент LLM'; rows=''.join(f'<tr><td>{r["rep"]}</td><td>{r["task"]}</td><td>{r["method"]}</td><td>{r["passed"]}/3</td><td>{r["eval_ms"]}</td></tr>' for r in raw)
    (a.out/'report.html').write_text(f'<!doctype html><html lang="ru"><meta charset="utf-8"><title>{title}</title><style>body{{font:16px system-ui;max-width:960px;margin:40px auto;padding:16px;background:#f6f7fa}} table{{border-collapse:collapse;width:100%;background:white}}td,th{{padding:8px;border-bottom:1px solid #ddd}}pre{{background:white;padding:20px;white-space:pre-wrap}}</style><h1>{title}</h1><p>Стенд UI-LLM • {len(raw)} измерений</p><pre>{html.escape(json.dumps(summary,indent=2,ensure_ascii=False))}</pre><table><tr><th>Блок</th><th>Задача</th><th>Метод</th><th>Тесты</th><th>Оценка, мс</th></tr>{rows}</table></html>'); print(json.dumps(summary,indent=2))
if __name__=='__main__': main()
