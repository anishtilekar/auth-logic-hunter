# Neurosymbolic Auth-Logic Hunter

Finds multi-step and race-condition authorization / business-logic bugs in web APIs, proves each one with Z3, and then reproduces it against the running app — instead of reporting an LLM's guess.

A finding only reaches you with three things attached: the attack chain, the SMT proof that the chain can violate a stated invariant, and the live HTTP evidence that it actually did. Chains the solver refutes, or that the app turns out to enforce, are kept and shown as `info` rather than quietly dropped.

Full build plan, phase status, and architecture decisions: **[PROJECT_PLAN.md](PROJECT_PLAN.md)** — read that first in any new session.

## How it works

| Stage | What it does |
|---|---|
| 1 · State model | Parses the target's OpenAPI spec into resources/endpoints/transitions, and scans its source for ownership checks and check-then-act (raceable) patterns |
| 2 · Invariants | An LLM proposes the security rules that *should* hold — ownership, role, single-use — with a confidence and a rationale citing the evidence |
| 3 · Hypotheses | An LLM proposes multi-step attack chains, including concurrent (race) chains, that would violate them |
| 4 · Encoder | Binds each chain to the model and encodes it as SMT constraints, searching every interleaving for races |
| 5 · Solver | Z3 decides it: `sat` yields a concrete witness, `unsat` an unsat core. Refuted chains feed back into stage 3 |
| 6 · Replay | Fires each proven witness at the live app and reports `confirmed` / `refuted` / `inconclusive` with per-request evidence |

## Quickstart (localhost)

**Prerequisites:** Docker Desktop, Node 22+, [uv](https://docs.astral.sh/uv/), and JDK 17 + Maven (only for the seeded race target).

**1. Configure.** Copy `.env.example` to `.env` and set a key for the tier you want. `LLM_ENV=prod` uses DeepSeek V4 Pro on Together (`TOGETHER_API_KEY`); `LLM_ENV=dev` (the default) uses GLM 5.2 on OpenRouter (`OPENROUTER_API_KEY`). Both are paid: the free variants were withdrawn in September 2026. Every run is hard-capped at ₹50 of LLM spend (`LLM_BUDGET_INR`), checked before each call.

```bash
cp .env.example .env
```

**2. Start Postgres.**

```bash
docker compose -f docker/docker-compose.yml up -d postgres
```

> **Windows:** if Docker Desktop fails to start with `starting services: initializing ... Engine: listening on unix://...: remove ...: The file cannot be accessed by the system`, run `powershell -ExecutionPolicy Bypass -File scripts/start-docker.ps1`. That error is a stale-socket bug in Docker Desktop, and "Reset to factory defaults" does **not** fix it — the script does. See the comments at the top of the script for the details.

**3. Run the backend.**

```bash
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --app-dir src --port 8000
```

**4. Run the dashboard** (separate terminal):

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** — it proxies `/api/*` to the backend on `:8000`.

### Start a run

From the dashboard's **New scan**, from the CLI (below), or over the API:

```bash
curl -X POST localhost:8000/runs -H "Content-Type: application/json" -d '{"target_name":"crapi"}'
```

Pass `"replay": true` to also fire each proven witness at the live target (off by default — it sends real requests and needs the target running).

Each completed run has a self-contained, printable HTML report at `/runs/<id>/report`, linked from the run page. The run page shows the six stages live, the attack chain, the Z3 witness, the replay requests and responses, and the run's token use and ₹ cost.

### CLI

The same pipeline without the dashboard or a database:

```bash
cd backend
uv run authhunter scan --target seeded-race --replay --html report.html --md report.md --json results.json
```

`--target` takes a name under `targets/` or a path to any app root with an `openapi-spec/` folder and its service sources. The exit code is `0` when nothing reaches `--fail-on` (default `high`), `1` when a finding does, and `2` on a scan error, so CI can gate on it. Other flags: `--llm-env`, `--rounds`, `--budget-inr`, `--base-url`, `--quiet`.

### GitHub Action

`action.yml` at the repo root wraps the CLI. It writes the Markdown summary to the job summary, uploads the HTML/JSON reports as an artifact, then applies the severity gate:

```yaml
- uses: anishtilekar/auth-logic-hunter@v1.0.0
  env:
    TOGETHER_API_KEY: ${{ secrets.TOGETHER_API_KEY }}
  with:
    target: path/to/app        # contains openapi-spec/ and the sources
    fail-on: high
    budget-inr: "50"
```

While this repository is private, other repositories can use the action only after access is granted under the repo's Settings → Actions → Access. Inside this repo, use `uses: ./`. `.github/workflows/authhunter-scan.yml` is a working example. It is opt-in (a manual run, or a PR labelled `authhunter`), so LLM credits aren't spent on every push.

### Targets

**crAPI** (the primary benchmark, vendored as a submodule). Start it with its own compose file. With replay on, each run signs up fresh throwaway crAPI accounts for its actors and replays with their real JWTs:

```bash
docker compose -f targets/crapi/deploy/docker/docker-compose.yml up -d
```

**seeded-race** — a small Spring Boot coupon service with a deliberately planted non-atomic double-redeem, since crAPI has no race conditions. This is the end-to-end demo for the race half of the pipeline:

```bash
cd targets/seeded-race/services/coupon-service
mvn -q -DskipTests package
java -jar target/coupon-service-0.1.0.jar     # listens on :8090
```

Then run it with replay on:

```bash
curl -X POST localhost:8000/runs -H "Content-Type: application/json" \
  -d '{"target_name":"seeded-race","replay":true}'
```

See [targets/README.md](targets/README.md) for more, including how to reproduce the planted bug by hand.

## Evaluation

No public benchmark has the inputs our pipeline needs, so the evaluation uses a defined benchmark: crAPI and VAmPI (third-party, labels from their own docs and code), plus two small targets we built with vulnerable and fixed builds. The protocol, its limits and every change made to the tool after seeing a target are in **[eval/benchmark/README.md](eval/benchmark/README.md)**. Ground truth, scoring rules, baselines and results are in [`eval/`](eval/); the tables are in **[eval/RESULTS.md](eval/RESULTS.md)**. In summary:

- **Vulnerable/fixed pairs (no LLM):** on seeded-authz and VAmPI the same chains are proven by Z3 and replayed live against both builds. Every provable bug is confirmed on the vulnerable build, and nothing is reported on the fixed builds or the controls. Two bugs are not found (an unpaid order shipping; changing another user's password on VAmPI), and the protocol says why.
- **Seeded race:** the double-redeem race is proven and replay-confirmed in every run (100% recall and precision).
- **Semgrep:** its default and OWASP rulesets make no access-control-class findings on either target.
- **crAPI:** two of the four in-scope crAPI bugs were found in archived free-tier runs.
- **Pending a paid key:** the prod-model reruns and the LLM-only baseline. `RESULTS.md` ends with the commands to run them.

## Demo

[docs/DEMO.md](docs/DEMO.md) is a timed walkthrough for presenting the tool, with a fallback that needs no LLM calls.

Project materials are grouped under [`docs/`](docs/): the [capstone presentation guide](docs/capstone-presentation-guide.docx) and the [PlantUML diagrams](docs/diagrams/README.md).

## Repo layout

```
/backend    FastAPI + the six-stage pipeline + `authhunter` CLI (Python, uv)
/frontend   React + Vite + TypeScript dashboard
/eval       Ground truth, baselines, scorer and results
/docs       Demo, presentation guide, and UML diagrams
  /diagrams PlantUML source files
/targets    Benchmark/target apps (crAPI, seeded race-condition service)
/docker     docker-compose.yml for Postgres
/scripts    Local dev helpers
action.yml  GitHub Action wrapping the CLI
```

## Checks

```bash
cd backend  && uv run ruff check . && uv run mypy src && uv run pytest
cd frontend && npm run lint && npm run build
```
