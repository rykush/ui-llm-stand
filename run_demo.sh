#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
export RUN_UID=$(id -u) RUN_GID=$(id -g)
run="demo-$(date -u +%Y%m%dT%H%M%SZ)"
sudo --preserve-env=RUN_UID,RUN_GID docker compose build
sudo --preserve-env=RUN_UID,RUN_GID docker compose run --rm evaluator --mode calibration --reps 5 --out "/app/results/$run"
printf '\nResults: %s/results/%s\n' "$PWD" "$run"
