# CanaryGate

CanaryGate verifies an API release before rollout. It replays an HTTP workload against a baseline and canary, compares status and JSON response shape, calculates latency percentiles, and blocks a release if a configured SLO is violated.

> **Live demo:** Enable GitHub Pages in the repository settings, then push `main`; the included workflow publishes the preloaded dashboard at `https://<github-user>.github.io/canarygate/`. You can alternatively import the repository into Vercel with root directory `dashboard` and `NEXT_PUBLIC_DEMO_MODE=true`.

![CanaryGate dashboard preview](docs/dashboard-preview.svg)

![CanaryGate architecture](docs/architecture.svg)

## Architecture

```text
workload.json -> Go replayer -> FastAPI control plane -> PostgreSQL
                       |                |                  |
                 OTEL/Prometheus     Redis queue       Next.js dashboard
```

The Go engine is intentionally standalone: it can run in CI without the control plane. The control plane persists results and evaluates release policy; the dashboard is an operator view.

## Quick start

```bash
cp .env.example .env
docker compose up --build
curl http://localhost:8000/health
```

Run a reproducible three-pass, 5,000-request benchmark:

```bash
./scripts/benchmark.sh
```

Set `CANARY_LATENCY_SPIKE=true` or `CANARY_SCHEMA_DRIFT=true` before the command to demonstrate a blocked release. The script prints each gate outcome and median canary P95; retain that terminal output as the source for any resume benchmark claim.

Run a local check against two compatible endpoints:

```bash
cd replayer
go run . -baseline http://localhost:8080 -canary http://localhost:8081 -workload ../samples/workload.json -concurrency 20
```

## Contract

`POST /runs` accepts a completed replay report. A run is blocked when it has a breaking response difference or its canary P95 exceeds baseline P95 by more than `max_p95_regression_pct` (default 15%). No LLM is needed to explain a failure: the explanation is generated only from observed fields and status codes.

## Repository layout

- `replayer/` — Go bounded-worker HTTP shadow/replay engine
- `control-plane/` — FastAPI API, SQLAlchemy persistence, Redis-ready queue seam
- `demo-targets/` — baseline/canary FastAPI targets with deterministic regression toggles
- `scripts/benchmark.sh` — three-run 5,000-request benchmark runner
- `dashboard/` — Next.js operator dashboard
- `action/` — composite GitHub Action for PR release gates
- `infra/terraform/` — AWS starter infrastructure (ECR, ECS, RDS, S3)

## Production notes

Traffic should be scrubbed before storage/replay. Use least-privilege task roles, Secrets Manager for database credentials, private subnets for RDS, and authenticated ingestion before exposing this outside a development network.
