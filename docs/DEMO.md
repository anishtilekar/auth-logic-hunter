# Demo script (about 10 minutes)

A walkthrough for the final presentation. Part A runs live and needs a paid LLM key. Part B needs no LLM calls at all and is the fallback when there is no key or the network is unreliable. Both parts show the same story: **the LLM proposes, Z3 decides, and replay shows it on the running app.**

## Before the session (10 minutes, once)

Run these from the repository root, each in its own terminal.

1. Start Postgres:

   ```powershell
   docker compose -f docker/docker-compose.yml up -d postgres
   ```

2. Start crAPI. Wait about 2 minutes until `crapi-web` reports healthy:

   ```powershell
   docker compose -f targets/crapi/deploy/docker/docker-compose.yml up -d
   ```

3. Start the seeded race target (port 8090):

   ```powershell
   java -jar targets/seeded-race/services/coupon-service/target/coupon-service-0.1.0.jar
   ```

4. Start the backend (port 8000):

   ```powershell
   cd backend; python -m uv run uvicorn app.main:app --app-dir src --port 8000
   ```

5. Start the dashboard on http://localhost:5173:

   ```powershell
   cd frontend; npm run dev
   ```

**Checks before going on stage:**
- The header's status dot is green and shows the LLM tier and the ₹ cap.
- For Part A, `.env` has `LLM_ENV=prod` and `TOGETHER_API_KEY` set.
- Archived run **#61** (seeded-race, critical, confirmed) opens. It is the Part B fallback.

## Part A: live (needs a paid key)

| Time | Do | Say |
|---|---|---|
| 0:00 | Open **New scan**. Point at the right-hand "What runs" list. | Six stages. The LLM only *proposes* rules and attack chains; nothing is reported on its word. |
| 0:45 | Pick **seeded-race**, leave replay on, and press **Start scan**. | This is a coupon service with a check-then-act race we planted. |
| 1:00 | Watch the pipeline rail fill in: Model → Invariants → Hypotheses → Encode → Prove → Replay. | Each chain becomes an SMT problem. Z3 searches every interleaving of the concurrent requests. |
| 2:00 | Open the **Critical** finding. | Attack chain: the victim creates a coupon, then the attacker sends two concurrent redeems. Proof: Z3's witness interleaving (check, check, write, write). Replay: both redeems returned 200, so the coupon was used twice. |
| 3:00 | Switch the findings filter to **Refuted**. | Chains the solver refuted stay visible. "We checked this and it holds" is a result too. |
| 3:30 | Point at the run meta line (tokens, ₹). | Every run is capped at ₹50, checked before each LLM call. Here is what this run actually cost. |
| 4:00 | Click **HTML report**. | A self-contained file, the same one the CLI and the GitHub Action produce. |
| 4:30 | In a terminal, from `backend`, run the scan below. | The same pipeline headless, for CI. The exit code gates the build. |

```powershell
python -m uv run authhunter scan --target crapi --replay --md report.md
```

The crAPI scan takes 1 to 3 minutes. Let it run while you open `eval/RESULTS.md`.

## Part B: no LLM calls (fallback)

| Time | Do | Say |
|---|---|---|
| 0:00 | Dashboard, then **Runs**. Point at the severity strip and the history table. | Past runs, with the solver's decision and live confirmation for each. |
| 0:30 | Open run **#61** (seeded-race). Walk through the attack chain, the proof and the replay, as in Part A from 2:00. | Same evidence, recorded from an earlier run. |
| 2:00 | Run the Z3 race proofs live (command below). | Z3 proves the double-redeem and refutes the locked version, live, in seconds, without any LLM. |
| 3:00 | Run the crAPI login check (command below). | Fresh throwaway crAPI accounts and real JWTs, so replay acts as real users. |
| 4:00 | Open `eval/RESULTS.md`. | Results against ground truth, next to Semgrep. Semgrep makes no access-control claims on either target; the race is proven and replayed every time. |

The Z3 race proofs, run from `backend`:

```powershell
python -m uv run pytest -q tests/pipeline/test_race_solver.py tests/pipeline/test_seeded_race_target.py
```

The crAPI login check, run from `backend` with crAPI up:

```powershell
python -m uv run python -c "import asyncio; from app.pipeline.stage6_replay.auth import crapi_tokens; print(list(asyncio.run(crapi_tokens('http://localhost:8888', ('victim','attacker')))))"
```

## Likely questions

- **"Isn't this just an LLM guessing?"** No finding is reported unless Z3 proves the chain violates the invariant. Replay then checks it on the real app, and a refuted replay downgrades it to `info`.
- **"Why not Semgrep or CodeQL?"** These bugs are about sequences of requests by different users, and about timing. Single-location patterns can't express them. See `eval/RESULTS.md`.
- **"What does it cost?"** Real token usage is recorded per run. There is a hard cap (default ₹50), and the call that would cross it is never sent.
- **"What's out of scope?"** Injection, data exposure in responses, JWT forgery and rate limiting. These are listed per crAPI challenge in `eval/ground_truth.json`.
