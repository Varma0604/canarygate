#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
docker compose up -d --build baseline canary api
until curl -fsS http://localhost:8080/v1/health >/dev/null; do sleep 1; done
results=()
for run in 1 2 3; do
  report="$(docker run --rm --network canarygate_default -v "$root:/workspace" -w /workspace/replayer golang:1.22 go run . -baseline http://baseline:8080/v1 -canary http://canary:8080/v2 -workload /workspace/samples/workload.json -requests 5000 -concurrency 50)"
  verdict="$(printf '%s' "$report" | curl -fsS -X POST http://localhost:8000/runs -H 'content-type: application/json' -d @-)"
  p95="$(printf '%s' "$report" | python3 -c 'import json,sys; print(json.load(sys.stdin)["canary_p95_ms"])')"
  results+=("$p95")
  printf 'run %s: P95=%sms gate=%s\n' "$run" "$p95" "$(printf '%s' "$verdict" | python3 -c 'import json,sys; print(json.load(sys.stdin)["decision"])')"
done
printf '%s\n' "${results[@]}" | sort -n | awk 'NR==2{print "median canary P95=" $1 "ms"}'
