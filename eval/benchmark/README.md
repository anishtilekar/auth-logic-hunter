# Benchmark protocol

No public benchmark covers multi-step and race authorization bugs with the inputs our pipeline needs (an OpenAPI spec, source code, a runnable app, labelled bugs). This folder defines the one we use, and how we tried to keep it honest.

## What is in the benchmark

| Target | Origin | Bugs in scope | Build pair | Labels |
|---|---|---|---|---|
| crAPI | OWASP, third party | 4 of its 18 challenges | no | `eval/ground_truth.json`, from crAPI's own challenge docs |
| VAmPI | erev0s, third party (MIT) | 2 | yes (`vulnerable=1/0`) | `vampi.labels.json`, from its own `if vuln` branches |
| seeded-authz | ours | 4 (BOLA, BFLA, state order, race) | yes (`--fixed`) | `seeded-authz.labels.json` |
| seeded-race | ours | 1 (race) | no | `eval/ground_truth.json` |

Two of four targets are not ours. For those, the labels come from reading someone else's documented bugs, not from our design.

## Rules we followed

1. **Labels are frozen before results, with one exception.** VAmPI's labels were committed (`df0b4e4`) before any scan of it, and the paired VAmPI run came after; `git log -- eval/benchmark` shows the order. For seeded-authz the order was weaker: the bug design was written into the service's own docstring first (which endpoints are planted, which are controls), but the paired script was run once before `seeded-authz.labels.json` was written, and both were committed together. The labels file restates that design and was not changed after the run, but treat it as less strong evidence than the VAmPI order. Anything learned after a run is recorded below, not edited into the labels.
2. **Controls.** Every target that we built or could read includes correct endpoints. They measure false positives. A report on a control counts against the tool.
3. **Fixed builds.** The same service with only the planted bugs repaired. A finding on a fixed build is a false positive by construction. This is the strongest check, because it cannot be explained away by label choices.
4. **Out of scope is written down.** Every excluded bug has a reason (`ground_truth.json`, `vampi.labels.json`). No tool is scored on them, ours or the baselines.
5. **Hand-written chains for the no-LLM runs.** Written from the API's documented intent (spec summaries), not from the tool's output.
6. **Baselines on the same labels.** Semgrep is scored by location against each bug's handler span. The LLM-only baseline uses the same model and inputs, without the solver (not yet run; needs a paid key).

## Limits (read these before citing a number)

- **We wrote seeded-authz.** The planted bugs are textbook patterns. A tool that finds them has shown it works on those patterns, not that it generalises. The independent evidence is crAPI and VAmPI.
- **Small sample.** 5 in-scope bugs on third-party apps, 4 on our own. Differences of one bug are noise.
- **The paired runs have no LLM.** They test Z3 plus replay, i.e. whether a proposed chain is decided correctly. They say nothing about whether the LLM proposes the right chains. That part needs paid runs (`eval/RESULTS.md` lists the commands).
- **Hand-written chains are favourable to the tool.** A human who knows the bug writes a good chain. The honest end-to-end numbers come from the LLM runs.

## What the runs showed (recorded after the runs)

- **seeded-authz:** B1, B2 and B4 are proven by Z3 and confirmed by replay on the vulnerable build. On the fixed build Z3 still says "satisfiable" (it reasons about the model, which is identical), and replay refutes all of them. Nothing is reported on the fixed build or on the controls. **B3 (unpaid order ships) is not found**: `state_precondition` has no SMT encoding, so Z3 returns `unsupported`. This is a known limitation, not hidden.
- **VAmPI V1 (book BOLA):** confirmed on the vulnerable build (200, 200), refuted on the fixed build (200, 404). The admin-delete control is refuted in both (401).
- **VAmPI V2 (password change of another user): not found.** Z3 returns `unsat` with the reason "no step touches an endpoint governed by the invariant". The model cannot express a victim *registering* and an attacker acting on that account, because `register` is an action, not a create of a `user` instance. This is a real modelling gap in Stage 1/4, found by this benchmark. VC2 (the hard control) is unprovable for the same reason, so it says nothing about replay's weakness to 2xx-on-no-op responses.
- **Semgrep** reports nothing in the access-control class on seeded-authz, VAmPI or seeded-race, and nothing at the bug locations on crAPI.

## First prod-tier LLM run (step 1: seeded-race, seeded-authz, VAmPI; one repeat each; Rs 3.54 total)

Recorded as observed; labels and scoring were not changed afterwards.

- **seeded-race:** the race was proven and confirmed live. The LLM-only baseline also names it.
- **seeded-authz:** B1 (BOLA) and B4 (race) were proven and confirmed live.
  - **B2 was also confirmed live**: the attacker really deleted the victim's invoice through the admin route. But the LLM attached an *ownership* invariant to it, not *role_required*. Under the frozen labels a class mismatch does not count, so B2 scores as missed. It is counted as a live-confirmed finding outside the labels, so it does not hurt precision. crAPI's label for the same kind of bug (challenge 7) accepts both classes. We did not change seeded-authz's labels to match after the fact.
  - B3 was missed, as expected (no encoding). The LLM instead proposed "attacker ships the victim's order", and replay correctly refuted it with a 403.
- **VAmPI:** both proofs ended *inconclusive*, not confirmed.
  - The LLM's chains began with `POST /users/v1/register` and `POST /books/v1` without the request bodies those endpoints need, so the setup steps returned 400 and the violating step never ran.
  - Replay reports this honestly as inconclusive rather than refuted. V1 still counts as found (proven), but none was confirmed.
  - The `body` field exists, but the Stage 3 prompt does not ask the LLM to use it. This is a real gap, not fixed here.
- **LLM-only baseline:** higher recall on these small apps (all 4 seeded-authz bugs, both VAmPI bugs) but lower precision on VAmPI (33%).
  - On apps this small, a strong model can name the bugs by reading the code.
  - What it cannot do is show any of them actually happening (0 confirmed). And because VAmPI's and seeded-authz's fixed builds have the same source as the vulnerable ones, it would make the same claims about the fixed builds, where every one would be false. Running our pipeline on the fixed builds is the direct test of that difference.

## Fixed builds, LLM end to end (Rs 2.29 total)

Our pipeline scanned the same targets, with replay pointed at the fixed builds (seeded-authz `--fixed` on :8092, VAmPI `vulnerable=0` on :5001). The LLM-only baseline was run again on identical input, since it never contacts the app.

- **seeded-authz, ours: 0 findings reported.** Z3 proved 5 chains, which it must, because the model is the same, and replay refuted all 5 (four 403s, and a race that held). On the vulnerable build the same pipeline confirmed 3. This is the clearest evidence that replay, not the LLM's opinion, decides what gets reported.
- **seeded-authz, LLM only: 5 claims**, the same bugs as before. Every one is false on this build, and the baseline has no way to tell.
- **VAmPI, ours: 2 findings left at medium**, none confirmed. Replay never reached the violating step: the same missing-request-body problem as on the vulnerable build. So on VAmPI the LLM-driven run does not separate the two builds. The hand-written chains in the no-LLM pair do: V1 confirmed on the vulnerable build, refuted on the fixed build.
- **VAmPI, LLM only: 0 claims**, from exactly the same input that produced 6 claims an hour earlier. The baseline's output varies run to run on identical input. One run each is not enough to put a number on that, but it is worth noting.

## crAPI, LLM end to end (Rs 2.13 total, after restarting Docker's VM for memory)

- **Ours: 2 of 4 bugs found** (c1 vehicle-location BOLA, c8 order PUT). Precision 29%. **0 confirmed live.**
  - 7 of the 8 findings were proven by Z3, and every replay was *inconclusive*.
  - The victim's setup request (create an order, post or vehicle; upload a video) was sent without the body it needs. It got a 400, or a 500 for the video upload, so the attack step never ran.
  - This is the same request-body gap as on VAmPI, and it is now the main thing limiting the pipeline on third-party apps.
  - Replay reported it as inconclusive, never as confirmed or refuted, which is the correct behaviour for evidence it could not collect.
- **LLM only: 2 of 4 found** (c7, c8), 10 claims, precision 20%, nothing confirmed.
- **Semgrep: 0.**
- The archived free-tier crAPI runs (25% recall) stay in their own row and are not merged with this one.

## Round 2, after the request-body fix (VAmPI + crAPI, Rs 3.51)

Saved as `*-2.json`; round 1 kept for comparison. The fix did make setup requests carry valid bodies, but it did not turn into new confirmed in-scope bugs, and it surfaced a false positive worth stating plainly.

- **crAPI confirmed a false positive.** With the body filled, the victim's `POST /community/api/v2/community/posts` succeeded, and the attacker's read of another user's post returned 200, so replay marked it **confirmed**. But crAPI forum posts are public by design (`GetPostByID` has no owner check, and challenge 1's own exploit relies on posts being public). The LLM's invariant "only the author may view their post" is simply wrong, so the "confirmed" is a false positive that replay cannot catch: the request is *meant* to succeed. This is recorded in `ground_truth.json` as a documented non-bug, and the scorer now counts a reported finding on such an endpoint as a false positive rather than a "novel" win. It is the clearest limitation the whole evaluation found: **replay confirms that a request succeeded, not that the invariant was right.**
- **crAPI in-scope bugs: still 0 confirmed.** The remaining setup requests fail for reasons the body fix does not touch: the video upload is multipart (HTTP 500), order creation returns 500 (the seeded product the example body references is not present), and vehicle creation needs a real signup-and-verify flow (HTTP 403).
- **VAmPI: still 0 confirmed via the LLM.** Register no longer returns 400, but the LLM's chains capture `username` from the register response, which does not echo it, so the path param cannot be resolved (`invalid` / `inconclusive`). The no-LLM paired run still confirms V1 on the vulnerable build and refutes it on the fixed build.

Net: the body fix is a correct generic improvement, but the deeper blockers on third-party apps are response-capture shape, multipart uploads and target data, not missing bodies. These are left as they are.

## Round 3, after four generic improvements (Rs ~7)

Saved as `*-3.json`; earlier rounds kept. Measured, not tuned afterwards.

- **seeded-authz: recall 50% to 75% (B1/B2/B3/B4 now all reachable).** B3 (unpaid order ships) is proven and confirmed live via the new state_precondition encoding. B2 is now also labelled `role_required` correctly (as well as ownership). Precision stays 100% on the vulnerable build; the fixed build still reports 0 (everything refuted) against the LLM-only baseline's 5 false claims.
- **VAmPI: V1 confirmed live end to end for the first time.** The capture-from-request and body-fill changes let the register-then-read chain complete, so the book BOLA is proven and replay-confirmed. Precision rose to 44%.
  - Two findings here needed honest classification, both verified from VAmPI's source: `PUT /users/v1/{username}/email` is a **control** (it always edits the caller's own email and returns 2xx), so a "confirmed" there is a false positive — a clean example that **replay confirms a request succeeded, not that a cross-user violation occurred**. `GET /users/v1/{username}` is a **real BOLA present in both builds** that the frozen in-scope set didn't list; it is excluded from scoring (no post-hoc credit). Both are recorded in `ground_truth.json` with a `kind` (`non_bug` / `excluded`), and the scorer honours it.
- **crAPI: recall 50% to 58%, precision 29% to 37%.** c7 (admin video BFLA) is now found. In-scope bugs are still 0 confirmed live: the blockers are a multipart video upload (500), a missing seed product for order creation (500) and a signup-and-verify flow for vehicles (403) — none of which the four changes address.
- **The community-post false positive did not recur** in round 3 (the Stage 2 public-resource caution), though one run is not proof it is fixed.

## Changes made to the tool after seeing a target

Listed so no one has to wonder whether we tuned the tool to the test:

1. **Service-prefix detection (Stage 1).** The VAmPI model had most endpoints in a meaningless `unknown` resource, because the parser treated every first path segment as a gateway prefix. It now treats a first segment as one only when `/api` follows it. The change is generic (a regression test covers it) and crAPI's model is byte-for-byte the same 25 resources.
2. **Literal request bodies in replay.** A chain step can now carry a literal body (e.g. a new password); before, replay could only send captured values. Needed for any password or role change. Also generic and tested.

3. **Request bodies from the spec (Stages 1, 3, 6).** The first prod-tier runs showed replay stuck at *inconclusive* on VAmPI and crAPI: the LLM's setup steps (register a user, create an order, add a vehicle) were sent with no request body, so the app returned 400 and the attack step never ran. Stage 1 now extracts a typed sample body from each endpoint's OpenAPI `requestBody` (resolving one `$ref` level, using the spec's own `example`/`default` or a typed placeholder). Replay fills any body field a step did not set, and the Stage 3 prompt lists each endpoint's body fields so the LLM can override the ones an attack depends on. This is a generic change (a parser test covers it, and a direct check confirmed VAmPI register and book-create go from 400 to 200), **made after seeing the first-round results**. The round-2 runs below use it; the round-1 numbers above are kept unchanged for comparison.

4. **state_precondition encoding (Stages 2-5).** Round 1 missed seeded-authz B3 (an unpaid order can ship) because `state_precondition` invariants had no SMT form and returned `unsupported`. The encoder now models a per-instance `ready` bool: it starts false, a prerequisite action (pay) turns it true, and the guarded action (ship) violates the rule when `ready` was still false just before it. For this the invariant carries a new `prerequisite_endpoint_keys` field; without it the kind is still honestly `unsupported`. Stage 2 asks for that field, and Stage 3 proposes a violating chain (guarded action on a fresh instance, no prerequisite). Generic and tested: a SAT when the prerequisite is skipped, UNSAT when it runs first, and `unsupported` when no prerequisite endpoint is given. On the no-LLM seeded-authz pair all four planted bugs are now proven and confirmed on the vulnerable build (B3 was missed before), and still nothing on the fixed build or controls. **Made after round 1**; the round-3 LLM runs below use it, and B3 is no longer listed as a known limitation.

5. **Capture from the request, not just the response (Stage 6).** When a hypothesis step captures a value a later step needs (e.g. a username) and the endpoint's response does not echo it, replay now falls back to the value the request itself carried. This unblocks register-then-act chains on apps whose register returns only a status message. The response still wins when it has the value; unit-tested both ways.
6. **Stage 2 caution on public resources.** The round-2 false positive (an ownership invariant on crAPI's public forum posts) came from the LLM assuming ownership on a resource that is public by design. The Stage 2 prompt now tells it not to emit an ownership invariant for a resource that has a public "recent"/"all"/"feed"/list endpoint. This is a general principle, not a crAPI-specific rule, but it was added after seeing that false positive, so it is logged here. The scorer still counts any such finding as a false positive regardless.

Nothing else in the pipeline was changed in response to a benchmark result. In particular the V2 and B3 gaps were left as they are.

## Reproducing

```powershell
# no LLM, no cost
cd backend
python -m uv run python ../eval/paired_replay.py          # seeded-authz, both builds in-process
docker run -d --name vampi-vuln  -p 5000:5000 -e vulnerable=1 erev0s/vampi:latest
docker run -d --name vampi-fixed -p 5001:5000 -e vulnerable=0 erev0s/vampi:latest
python -m uv run python ../eval/paired_vampi.py
python eval/baselines/semgrep_baseline.py seeded-authz vampi   # needs Docker
cd ..; python -m uv run --project backend --with matplotlib python eval/score.py
```

LLM runs (paid, capped at Rs 100 for the whole evaluation) are in `eval/RESULTS.md`.
