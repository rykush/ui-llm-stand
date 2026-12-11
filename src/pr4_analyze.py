"""Offline analysis of PR4 raw measurements, with no external dependencies."""
import argparse, csv, html, json, statistics as st, math
from pathlib import Path
from datetime import datetime, timezone

def load(p): return json.loads(p.read_text())
def save(p,x): p.write_text(json.dumps(x,ensure_ascii=False,indent=2))
def quant(x,p):
    x=sorted(x); k=(len(x)-1)*p; i=int(k); return x[i]+(x[min(i+1,len(x)-1)]-x[i])*(k-i)
def stats(x):
    return {'n':len(x),'mean':st.mean(x),'median':st.median(x),'iqr':quant(x,.75)-quant(x,.25),'min':min(x),'max':max(x)} if x else {'n':0}
def svg(p,body,title,ylabel):
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="850" height="380" viewBox="0 0 850 380"><rect width="850" height="380" fill="white"/><g font-family="Arial,sans-serif" font-size="13" fill="#263447"><text x="45" y="25" font-size="17" font-weight="bold">{html.escape(title)}</text><text x="45" y="48">{html.escape(ylabel)}</text>{body}</g></svg>')
def line(x1,y1,x2,y2,c='#b7c3d0',w=1):return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="{w}"/>'
def label(x,y,t):return f'<text x="{x}" y="{y}">{html.escape(str(t))}</text>'
def dot(x,y,c):return f'<circle cx="{x}" cy="{y}" r="3.5" fill="{c}" fill-opacity=".72"/>'
COL={'plain':'#24599b','structured':'#b05a2a'}
def boxplot(p,blocks):
    y=lambda v:320-v*2.5; b=''
    for i in range(0,101,20): b+=line(70,y(i),800,y(i))+label(30,y(i)+4,i)
    for j,(m,v) in enumerate(blocks.items()):
        x=285+330*j; c=COL[m]; q1,q3=quant(v,.25),quant(v,.75); b+=line(x,y(min(v)),x,y(max(v)),c,2)
        b+=f'<rect x="{x-47}" y="{y(q3)}" width="94" height="{max(1,y(q1)-y(q3))}" fill="white" stroke="{c}" stroke-width="2"/>'+line(x-47,y(st.median(v)),x+47,y(st.median(v)),c,3)
        for k,a in enumerate(v): b+=dot(x-30+(k%10)*6,y(a),c)
        b+=label(x-42,347,m)
    svg(p,b,'Functional score by method','Block score, % (one point = one repetition block)')
def drift(p,rows,title,field,units):
    vals=[r[field] for r in rows if r.get(field) is not None]; vmax=100 if field=='score_pct' else max(vals+[1])*1.1; b=''; y=lambda v:320-v/vmax*250
    for i in range(6): v=vmax*i/5; b+=line(70,y(v),810,y(v))+label(8,y(v)+4,f'{v:.0f}')
    for r in rows:
        if r.get(field) is not None: b+=dot(70+740*(r['order']-1)/max(1,len(rows)-1),y(r[field]),COL[r['method']])
    b+=label(65,345,1)+label(790,345,len(rows))+label(340,365,'Run order')+label(590,48,'blue: plain / brown: structured')
    svg(p,b,title,units)
def ecdf(p,rows):
    vals=[r['generation_ms'] for r in rows if r.get('generation_ms') is not None]; vmax=max(vals+[1]); b=''
    for i in range(6): y=320-50*i; b+=line(70,y,800,y)+label(25,y+4,f'{i/5:.1f}')
    for m,c in COL.items():
        v=sorted(r['generation_ms'] for r in rows if r['method']==m and r.get('generation_ms') is not None); x0,y0=70,320
        for i,z in enumerate(v,1):
            x=70+730*z/vmax; y=320-250*i/len(v); b+=line(x0,y0,x,y0,c,2)+line(x,y0,x,y,c,2); x0,y0=x,y
        b+=line(x0,y0,800,y0,c,2)
    b+=label(65,345,'0')+label(750,345,f'{vmax/1000:.1f}s')+label(590,48,'blue: plain / brown: structured'); svg(p,b,'Generation latency ECDF','Cumulative fraction; seconds')
def analyze(run):
    host=load(run/'host-manifest.json'); aa=load(run/'aa/summary.json'); controls=load(run/'aa/controls.json'); target=run/'live' if (run/'live/summary.json').exists() else run/'aa'; summ=load(target/'summary.json'); rows=[json.loads(s) for s in (target/'raw.jsonl').read_text().splitlines()]; reps=summ['repetitions']; blocks={m:[st.mean(r['score_pct'] for r in rows if r['rep']==i and r['method']==m) for i in range(1,reps+1)] for m in COL}; cpu=[r.get('generation_metadata',{}).get('cpu_peak_sample_pct_of_quota') for r in rows]; cpu=[v for v in cpu if v is not None]; means=[r.get('generation_metadata',{}).get('cpu_mean_pct_of_quota') for r in rows]; means=[v for v in means if v is not None]; th=[r.get('generation_metadata',{}).get('cpu_throttle_events') for r in rows]; th=[v for v in th if v is not None]
    result={'summary':summ,'aa':aa,'controls_ok':all(c['score']==c['expected'] for c in controls),'cpu_peak_pct_quota':stats(cpu),'cpu_mean_pct_quota':stats(means),'cpu_throttle_events':sum(th) if th else None,'cpu_measured_runs':len(means),'generation_latency_ms':{m:stats([r['generation_ms'] for r in rows if r['method']==m and r['generation_ms'] is not None]) for m in COL},'block_scores':blocks,'by_method':{m:{**stats(blocks[m]),'all_pass':sum(r['all_pass'] for r in rows if r['method']==m),'errors':sum(bool(r['generation_error']) for r in rows if r['method']==m)} for m in COL},'by_task':{t:{m:st.mean(r['score_pct'] for r in rows if r['task']==t and r['method']==m) for m in COL} for t in sorted({r['task'] for r in rows})},'unknown_token_runs':sum(r['tokens'] is None for r in rows) if target.name=='live' else 0,'warmup_tokens':load(run/'input/warmup.json').get('total_tokens') if target.name=='live' else 0,'first_half_score':st.mean(r['score_pct'] for r in rows[:len(rows)//2]),'second_half_score':st.mean(r['score_pct'] for r in rows[len(rows)//2:]),'hypothesis_criteria_met':(summ['delta_pp']>=10 and summ['one_sided_sign_flip_p']<.05 and sum(bool(r['generation_error']) for r in rows if r['method']=='structured')<=sum(bool(r['generation_error']) for r in rows if r['method']=='plain')) if target.name=='live' else None}
    for sub in ['aa','live']:
        d=run/sub
        if not (d/'raw.jsonl').exists():continue
        rr=[json.loads(s) for s in (d/'raw.jsonl').read_text().splitlines()]; manifest=load(d/'manifest.json'); out=d/'manifests'; out.mkdir(exist_ok=True)
        for r in rr: save(out/f'{r["rep"]:02d}-{r["task"]}-{r["method"]}.json',{'host':host,'evaluator':manifest,'measurement':r})
    boxplot(run/'boxplot.svg',blocks); drift(run/'stability.svg',rows,'Score vs run order','score_pct','Functional score, %'); aa_rows=[json.loads(s) for s in (run/'aa/raw.jsonl').read_text().splitlines()]; drift(run/'aa-stability.svg',aa_rows,'A/A calibration: score vs run order','score_pct','Functional score, %')
    if target.name=='live': ecdf(run/'latency-ecdf.svg',rows); drift(run/'latency-stability.svg',rows,'Generation latency vs run order','generation_ms','Generation time, ms')
    save(run/'pr4-summary.json',result)
    figs=['boxplot.svg','stability.svg','aa-stability.svg']+(['latency-ecdf.svg','latency-stability.svg'] if target.name=='live' else [])
    (run/'pr4-report.html').write_text('<!doctype html><meta charset="utf-8"><title>ПР4 • UI-LLM</title><style>body{font:16px system-ui;max-width:980px;margin:32px auto;padding:16px}pre{white-space:pre-wrap;background:#f4f6f9;padding:16px}img{max-width:100%}</style><h1>ПР4 — '+('эксперимент LLM' if target.name=='live' else 'офлайн-калибровка')+'</h1><p>Данные сформированы автоматически. Офлайн-калибровка не является экспериментом с LLM.</p><pre>'+html.escape(json.dumps(result,ensure_ascii=False,indent=2))+'</pre>'+''.join(f'<h2>{f}</h2><img src="{f}">' for f in figs))
    print(json.dumps(result,ensure_ascii=False,indent=2)); return result
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('run',type=Path); analyze(p.parse_args().run)
