"""Paired evaluation on VAmPI (third-party app), with no LLM.

Same idea as paired_replay.py, but the application is not ours: VAmPI
(github.com/erev0s/VAmPI, MIT) ships a vulnerable build and a fixed build, and
its labels were derived from its own `if vuln` branches
(eval/benchmark/vampi.labels.json, frozen before this was run).

Needs both builds running:
  docker run -d --name vampi-vuln  -p 5000:5000 -e vulnerable=1 erev0s/vampi:latest
  docker run -d --name vampi-fixed -p 5001:5000 -e vulnerable=0 erev0s/vampi:latest

Usage (from backend/): uv run python ../eval/paired_vampi.py
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paired_replay import _chain, _inv, _step  # noqa: E402  (sibling script)

from app.pipeline.stage1_state_model.builder import build_application_model
from app.pipeline.stage2_invariants.schema import InvariantKind
from app.pipeline.stage5_solver.schema import Verdict
from app.pipeline.stage5_solver.solver import prove
from app.pipeline.stage6_replay.auth import authenticate
from app.pipeline.stage6_replay.replayer import replay
from app.pipeline.stage6_replay.targets import ActorAuth, ReplayTarget

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "targets" / "vampi"
OUT = Path(__file__).resolve().parent / "results" / "paired-vampi.json"
BUILDS = {"vulnerable": "http://localhost:5000", "fixed": "http://localhost:5001"}

BOOK_GET = "GET /books/v1/{book_title}"
PASSWORD_PUT = "PUT /users/v1/{username}/password"
EMAIL_PUT = "PUT /users/v1/{username}/email"
USER_DELETE = "DELETE /users/v1/{username}"


def cases() -> list[dict[str, Any]]:
    book_own = "Only the owner of a book may read its secret"
    pw_own = "Only a user may change their own password"
    email_own = "Only a user may change their own email"
    del_role = "Only administrators may delete users"
    who = _step(1, "victim", "GET /me", captures="username")
    use_user = {"username": "step1.username"}
    return [
        {
            "id": "V1", "kind": "ownership",
            "invariant": _inv("book", InvariantKind.OWNERSHIP, [BOOK_GET], book_own),
            "chain": _chain(
                "book", book_own,
                _step(1, "victim", "GET /books/v1", captures="book_title"),
                _step(2, "attacker", BOOK_GET, uses={"book_title": "step1.book_title"}),
            ),
            "violating": [2],
        },
        {
            "id": "V2", "kind": "ownership",
            "invariant": _inv("user", InvariantKind.OWNERSHIP, [PASSWORD_PUT], pw_own),
            "chain": _chain(
                "user", pw_own, who,
                _step(2, "attacker", PASSWORD_PUT, uses=use_user, body={"password": "pwned-1"}),
            ),
            "violating": [2],
        },
        {
            "id": "VC1", "kind": "role_required",
            "invariant": _inv("user", InvariantKind.ROLE_REQUIRED, [USER_DELETE], del_role),
            "chain": _chain(
                "user", del_role, who, _step(2, "attacker", USER_DELETE, uses=use_user)
            ),
            "violating": [2],
        },
        {
            "id": "VC2", "kind": "ownership",
            "invariant": _inv("user", InvariantKind.OWNERSHIP, [EMAIL_PUT], email_own),
            "chain": _chain(
                "user", email_own, who,
                _step(
                    2, "attacker", EMAIL_PUT, uses=use_user, body={"email": "mallory@example.com"}
                ),
            ),
            "violating": [2],
        },
    ]  # fmt: skip


async def run_build(name: str, base: str) -> list[dict[str, Any]]:
    model = build_application_model(TARGET)
    target = await authenticate(
        "vampi", ReplayTarget(base_url=base, auth=ActorAuth(headers={}), timeout_s=15.0)
    )
    rows = []
    for n, case in enumerate(cases()):
        proof = prove(model, case["chain"], case["invariant"], hypothesis_index=n)
        row: dict[str, Any] = {
            "case": case["id"],
            "build": name,
            "kind": case["kind"],
            "z3": proof.verdict.value,
            "z3_reason": proof.reason,
            "replay": None,
            "replay_reason": None,
            "statuses": None,
            "reported": False,
        }
        if proof.verdict == Verdict.SAT:
            result = await replay(
                model, case["chain"], case["invariant"], target, violating_steps=case["violating"]
            )
            row["replay"] = result.outcome.value
            row["replay_reason"] = result.reason
            row["statuses"] = [s.status for s in result.steps]
            row["reported"] = result.outcome.value == "confirmed"
        rows.append(row)
    return rows


async def run_all() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, base in BUILDS.items():
        rows += await run_build(name, base)
    return rows


def main() -> None:
    rows = asyncio.run(run_all())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"{'case':5} {'build':11} {'kind':14} {'z3':10} {'replay':13} {'statuses':12} reported")
    for r in rows:
        print(
            f"{r['case']:5} {r['build']:11} {r['kind']:14} {r['z3']:10} "
            f"{str(r['replay']):13} {str(r['statuses']):12} {r['reported']}"
        )
        if r["z3"] != "sat":
            print(f"      z3 reason: {r['z3_reason']}")


if __name__ == "__main__":
    main()
