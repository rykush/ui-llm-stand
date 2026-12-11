import json, random, hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT/'data/config.json').read_text())
TASKS = json.loads((ROOT/'data/tasks.json').read_text())
def schedule(reps):
    rng = random.Random(CONFIG['seed']); rows=[]
    for r in range(1,reps+1):
        block=[(r,t['id'],m) for t in TASKS for m in CONFIG['methods']]
        rng.shuffle(block); rows.extend(block)
    return rows
def prompt(task, method):
    req=task['requirements']; common='Return only a standalone HTML document with inline CSS and JavaScript. No external resources. '
    if method=='plain': return common+' '.join(req)
    return common+'\nTask: implement the following UI requirements.\nRequirements:\n'+'\n'.join(f'{i}. {r}' for i,r in enumerate(req,1))+'\nBefore returning, internally verify each requirement. Return only the final HTML.'
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
