#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mode=${1:-full}
case "$mode" in full|repeat|calibration) ;; *) echo 'Usage: bash run_pr4.sh [full|repeat|calibration]'; exit 2;; esac
export RUN_UID=$(id -u) RUN_GID=$(id -g)
mkdir -p results
reps=$(python3 -c 'import json; print(json.load(open("data/config.json"))["repetitions"])')
run="pr4-${mode}-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "results/$run"
D=(sudo --preserve-env=RUN_UID,RUN_GID docker compose -f compose.yaml -f compose.pr4.yaml)
"${D[@]}" build evaluator
export PR4_IMAGE_ID=$(sudo docker image inspect ui-llm-stand:0.2.0 --format '{{.Id}}')
export PR4_BASE_DIGEST=$(sudo docker image inspect mcr.microsoft.com/playwright/python:v1.57.0-noble --format '{{json .RepoDigests}}' 2>/dev/null || printf '[]')
python3 - "$run" "$mode" <<'PY'
import json,os,platform,subprocess,sys,datetime
from pathlib import Path
run,mode=sys.argv[1:]; p=Path('results')/run
def sh(*a): return subprocess.check_output(a,text=True).strip()
m={'started_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'mode':mode,'git_commit':sh('git','rev-parse','HEAD'),'git_dirty':bool(sh('git','status','--porcelain')),'image_id':os.environ['PR4_IMAGE_ID'],'base_digests':json.loads(os.environ['PR4_BASE_DIGEST']),'docker':sh('docker','--version'),'compose':sh('docker','compose','version'),'host':{'os':platform.platform(),'cpu_count':os.cpu_count(),'cpu_model':next((x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),None),'ram':Path('/proc/meminfo').read_text().splitlines()[0]},'config':json.loads(Path('data/config.json').read_text()),'resource_limits':{'generator_cpus':0.5,'generator_mem_mib':256,'evaluator_cpus':1.5,'evaluator_mem_mib':1536}}
(p/'host-manifest.json').write_text(json.dumps(m,indent=2))
PY
# The A/A checks use identical authored HTML and run before the paid study.
"${D[@]}" run --rm -T evaluator --mode calibration --reps 5 --out "/app/results/$run/aa"
if [[ "$mode" != calibration ]]; then
  "${D[@]}" run --rm generator --reps "$reps" --out "/app/results/$run/input"
  "${D[@]}" run --rm -T evaluator --mode live --reps "$reps" --input "/app/results/$run/input" --out "/app/results/$run/live"
fi
"${D[@]}" run --rm -T --entrypoint python evaluator src/pr4_analyze.py "/app/results/$run"
python3 - "$run" <<'PY'
import sys,zipfile
from pathlib import Path
p=Path('results')/sys.argv[1]
# Evidence contains no key, proxy or executable model HTML.
with zipfile.ZipFile(p/'evidence.zip','w',zipfile.ZIP_DEFLATED) as z:
 for f in sorted(p.rglob('*')):
  if f.is_file() and (f.suffix in {'.json','.jsonl','.csv','.svg'} or f.name=='pr4-report.html') and f.name!='raw.partial.jsonl': z.write(f,f.relative_to(p))
PY
printf '\nResults: %s/results/%s\nEvidence: results/%s/evidence.zip\n' "$PWD" "$run" "$run"
