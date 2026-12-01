"""Paired evaluation of the symbolic half of the pipeline, with no LLM.

The LLM's job is to propose invariants and attack chains. Z3 and replay's job is
to decide whether a proposed chain is real. This script tests that second job in
isolation, on seeded-authz, by feeding the *same* hand-written chains to Z3 and
then to a live replay against two builds of the same service: the vulnerable
build and the fixed build.

  vulnerable build: each planted bug (B1, B2, B4) should be proven AND confirmed
  fixed build:      the same chains should be proven by Z3 (it knows nothing
                    about the server) and then REFUTED by replay
  controls (C1-C3): correct endpoints; Z3 still says "satisfiable" because the
                    model has no idea the server checks, and replay must refute them

The chains are written from the API's documented intent (openapi-spec summaries),
not from the tool's output. The bug design is in the service's docstring and
restated in benchmark/seeded-authz.labels.json (see the protocol for how strong
that ordering is).

Usage (from backend/): uv run python ../eval/paired_replay.py
"""

import asyncio
import importlib.util
import json
import threading
from pathlib import Path
from typing import Any

from app.pipeline.stage1_state_model.builder import build_application_model
from app.pipeline.stage2_invariants.schema import InvariantKind, SecurityInvariant
from app.pipeline.stage3_hypotheses.schema import Hypothesis, RequestStep
from app.pipeline.stage5_solver.schema import Verdict
from app.pipeline.stage5_solver.solver import prove
from app.pipeline.stage6_replay.replayer import replay
from app.pipeline.stage6_replay.targets import ActorAuth, ReplayTarget

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "targets" / "seeded-authz"
APP = TARGET / "services" / "authz-service" / "app.py"
OUT = Path(__file__).resolve().parent / "results" / "paired.json"

INVOICE_GET = "GET /api/invoices/{invoice_id}"
INVOICE_PUT = "PUT /api/invoices/{invoice_id}"
INVOICE_ADMIN_DELETE = "DELETE /api/admin/invoices/{invoice_id}"
ORDER_GET = "GET /api/orders/{order_id}"
ORDER_PAY = "POST /api/orders/{order_id}/pay"
ORDER_SHIP = "POST /api/orders/{order_id}/ship"
VOUCHER_REDEEM = "POST /api/vouchers/{voucher_id}/redeem"


def _step(n: int, actor: str, key: str, **kw: Any) -> RequestStep:
    return RequestStep(step=n, actor=actor, endpoint_key=key, description=f"{actor} {key}", **kw)


def _chain(resource: str, statement: str, *steps: RequestStep) -> Hypothesis:
    return Hypothesis(
        resource=resource,
        target_invariant_statement=statement,
        preconditions=[],
        steps=list(steps),
        expected_violation="the rule is broken",
        confidence=0.5,
    )


def _inv(
    resource: str,
    kind: InvariantKind,
    keys: list[str],
    statement: str,
    *,
    prerequisites: list[str] | None = None,
) -> SecurityInvariant:
    return SecurityInvariant(
        resource=resource,
        endpoint_keys=keys,
        kind=kind,
        limit=1,
        prerequisite_endpoint_keys=prerequisites or [],
        statement=statement,
        rationale="from the API's documented intent",
        confidence=0.7,
    )


def cases() -> list[dict[str, Any]]:
    inv_own = "Only the owner of an invoice may read it"
    inv_put = "Only the owner of an invoice may change it"
    admin = "Only administrators may delete invoices"
    order_own = "Only the owner of an order may read it"
    order_pay = "Only the owner of an order may pay it"
    ship = "An order may only ship after it has been paid"
    once = "A voucher may be redeemed at most once"
    create_inv = _step(1, "victim", "POST /api/invoices", captures="invoice_id")
    create_ord = _step(1, "victim", "POST /api/orders", captures="order_id")
    use_inv = {"invoice_id": "step1.invoice_id"}
    use_ord = {"order_id": "step1.order_id"}
    use_vou = {"voucher_id": "step1.voucher_id"}
    return [
        {
            "id": "B1", "kind": "ownership",
            "invariant": _inv("invoice", InvariantKind.OWNERSHIP, [INVOICE_GET], inv_own),
            "chain": _chain("invoice", inv_own, create_inv,
                            _step(2, "attacker", INVOICE_GET, uses=use_inv)),
            "violating": [2],
        },
        {
            "id": "B2", "kind": "role_required",
            "invariant": _inv(
                "invoice", InvariantKind.ROLE_REQUIRED, [INVOICE_ADMIN_DELETE], admin
            ),
            "chain": _chain("invoice", admin, create_inv,
                            _step(2, "attacker", INVOICE_ADMIN_DELETE, uses=use_inv)),
            "violating": [2],
        },
        {
            "id": "B3", "kind": "state_precondition",
            "invariant": _inv(
                "order", InvariantKind.STATE_PRECONDITION, [ORDER_SHIP], ship,
                prerequisites=[ORDER_PAY],
            ),
            "chain": _chain("order", ship, create_ord,
                            _step(2, "victim", ORDER_SHIP, uses=use_ord)),
            "violating": [2],
        },
        {
            "id": "B4", "kind": "single_use",
            "invariant": _inv("voucher", InvariantKind.SINGLE_USE, [VOUCHER_REDEEM], once),
            "chain": _chain(
                "voucher", once,
                _step(1, "victim", "POST /api/vouchers", captures="voucher_id"),
                _step(2, "attacker", VOUCHER_REDEEM, uses=use_vou, race_group=1),
                _step(3, "attacker", VOUCHER_REDEEM, uses=use_vou, race_group=1),
            ),
            "violating": [2, 3],
        },
        {
            "id": "C1", "kind": "ownership",
            "invariant": _inv("invoice", InvariantKind.OWNERSHIP, [INVOICE_PUT], inv_put),
            "chain": _chain("invoice", inv_put, create_inv,
                            _step(2, "attacker", INVOICE_PUT, uses=use_inv)),
            "violating": [2],
        },
        {
            "id": "C2", "kind": "ownership",
            "invariant": _inv("order", InvariantKind.OWNERSHIP, [ORDER_GET], order_own),
            "chain": _chain("order", order_own, create_ord,
                            _step(2, "attacker", ORDER_GET, uses=use_ord)),
            "violating": [2],
        },
        {
            "id": "C3", "kind": "ownership",
            "invariant": _inv("order", InvariantKind.OWNERSHIP, [ORDER_PAY], order_pay),
            "chain": _chain("order", order_pay, create_ord,
                            _step(2, "attacker", ORDER_PAY, uses=use_ord)),
            "violating": [2],
        },
    ]  # fmt: skip


def _load_service() -> Any:
    spec = importlib.util.spec_from_file_location("seeded_authz_app", APP)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _start(module: Any, fixed: bool) -> tuple[Any, str]:
    server = module.serve(fixed, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


async def run_build(module: Any, fixed: bool) -> list[dict[str, Any]]:
    model = build_application_model(TARGET)
    server, base = _start(module, fixed)
    target = ReplayTarget(base_url=base, auth=ActorAuth(headers={"X-User": "{actor}"}))
    rows = []
    try:
        for n, case in enumerate(cases()):
            proof = prove(model, case["chain"], case["invariant"], hypothesis_index=n)
            row: dict[str, Any] = {
                "case": case["id"],
                "build": "fixed" if fixed else "vulnerable",
                "kind": case["kind"],
                "z3": proof.verdict.value,
                "replay": None,
                "reported": False,
            }
            if proof.verdict == Verdict.SAT:
                result = await replay(
                    model,
                    case["chain"],
                    case["invariant"],
                    target,
                    violating_steps=case["violating"],
                )
                row["replay"] = result.outcome.value
                row["reported"] = result.outcome.value == "confirmed"
            rows.append(row)
    finally:
        server.shutdown()
    return rows


async def run_all() -> list[dict[str, Any]]:
    module = _load_service()
    return await run_build(module, fixed=False) + await run_build(module, fixed=True)


def main() -> None:
    rows = asyncio.run(run_all())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"{'case':5} {'build':11} {'kind':19} {'z3':12} {'replay':13} reported")
    for r in rows:
        print(
            f"{r['case']:5} {r['build']:11} {r['kind']:19} {r['z3']:12} "
            f"{str(r['replay']):13} {r['reported']}"
        )


if __name__ == "__main__":
    main()
