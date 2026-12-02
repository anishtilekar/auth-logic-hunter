"""The evaluation scorer decides the headline numbers, so its matching rules are
tested directly: endpoint normalisation, de-duplication, the confirmed-novel
bucket, and Semgrep's file-level scoring."""

import importlib.util
import sys
from typing import Any

from app.core.paths import get_repo_root

_spec = importlib.util.spec_from_file_location(
    "eval_scoring", get_repo_root() / "eval" / "scoring.py"
)
assert _spec and _spec.loader
scoring = importlib.util.module_from_spec(_spec)
sys.modules["eval_scoring"] = scoring
_spec.loader.exec_module(scoring)

GT: dict[str, Any] = {
    "in_scope": [
        {
            "id": "bola",
            "endpoints": ["GET /v/{vehicleId}/location"],
            "classes": ["ownership"],
            "handler_spans": [["app/VehicleController.java", 10, 30]],
        },
        {
            "id": "race",
            "endpoints": ["POST /c/{code}/redeem"],
            "classes": ["single_use"],
            "handler_spans": [["app/Coupon.java", 1, 99]],
        },
    ]
}


def test_normalize_endpoint_ignores_param_names_and_slashes() -> None:
    assert scoring.normalize_endpoint("get /v/{id}/location/") == "GET /v/{}/location"
    assert scoring.normalize_endpoint("GET /v/{vehicleId}/location?x=1") == "GET /v/{}/location"


def test_duplicates_count_once_and_wrong_kind_is_fp() -> None:
    claims = [
        scoring.Claim("GET /v/{}/location", "ownership"),
        scoring.Claim("GET /v/{}/location", "ownership"),
        scoring.Claim("GET /v/{}/location", "role_required"),
    ]
    s = scoring.score_claims(claims, GT)
    assert (s.claims, s.tp, s.fp) == (2, 1, 1)
    assert s.found == ["bola"] and s.recall == 0.5


def test_confirmed_unmatched_claim_is_novel_not_fp() -> None:
    s = scoring.score_claims([scoring.Claim("GET /orders/{}", "ownership", confirmed=True)], GT)
    assert (s.novel, s.fp, s.precision) == (1, 0, 1.0)


def test_ours_uses_violating_step_endpoints_and_skips_refuted() -> None:
    run = {
        "hypotheses": [
            {
                "steps": [
                    {"step": 1, "endpoint_key": "POST /c"},
                    {"step": 2, "endpoint_key": "POST /c/{code}/redeem"},
                ]
            }
        ],
        "findings": [
            {
                "hypothesis_index": 0,
                "severity": "critical",
                "invariant_kind": "single_use",
                "witness": {"violating_steps": [2]},
                "replay": {"outcome": "confirmed"},
            },
            {"hypothesis_index": 0, "severity": "info", "invariant_kind": "single_use"},
        ],
    }
    claims = scoring.claims_from_ours(run)
    assert claims == [scoring.Claim("POST /c/{}/redeem", "single_use", True)]
    assert scoring.score_claims(claims, GT).confirmed_found == ["race"]


def test_semgrep_scores_by_handler_span_and_cwe() -> None:
    results = [
        {
            "path": "/src/app/VehicleController.java",
            "start": {"line": 12},
            "extra": {"metadata": {"cwe": ["CWE-639: IDOR"]}},
        },
        {
            "path": "/src/app/VehicleController.java",
            "start": {"line": 80},
            "extra": {"metadata": {"cwe": "CWE-862: Missing Authz"}},
        },
        {
            "check_id": "python.django.security.injection.tainted-sql-string",
            "path": "/src/app/Coupon.java",
            "start": {"line": 5},
            "extra": {"metadata": {"cwe": ["CWE-915: Mass Assignment"]}},
        },
        {"path": "/src/app/Coupon.java", "extra": {"metadata": {"cwe": ["CWE-89: SQLi"]}}},
    ]
    s = scoring.score_semgrep(results, GT)
    assert (s["claims"], s["tp"], s["fp"], s["other_class_results"]) == (2, 1, 1, 2)
    assert s["found"] == ["bola"]


def test_missing_kind_is_recovered_from_run_invariants() -> None:
    run = {
        "invariants": [{"statement": "Only owners see location.", "kind": "ownership"}],
        "hypotheses": [{"steps": [{"step": 1, "endpoint_key": "GET /v/{id}/location"}]}],
        "findings": [
            {
                "hypothesis_index": 0,
                "severity": "medium",
                "invariant_statement": "Only owners see location.",
            }
        ],
    }
    assert scoring.score_claims(scoring.claims_from_ours(run), GT).found == ["bola"]


def test_evaluation_budget_limits_allowance_and_stops(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import pytest

    spec = importlib.util.spec_from_file_location(
        "eval_budget", get_repo_root() / "eval" / "budget.py"
    )
    assert spec and spec.loader
    budget = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(budget)
    monkeypatch.setattr(budget, "LEDGER", tmp_path / "spend.json")
    monkeypatch.setattr(budget, "LIMIT_INR", 100.0)
    monkeypatch.setattr(budget, "PER_RUN_INR", 50.0)

    assert budget.allowance() == 50.0
    budget.record("a", 40.0)
    budget.record("b", 35.0)
    assert budget.allowance() == 25.0  # only what is left of the 100
    budget.record("c", 24.0)
    with pytest.raises(SystemExit):
        budget.allowance()


def test_confirmed_finding_on_documented_non_bug_is_a_false_positive() -> None:
    gt = {
        "in_scope": GT["in_scope"],
        "out_of_scope": [{"challenge": "public", "endpoints": ["GET /public/{id}"]}],
    }
    # Confirmed, but the endpoint is a documented non-bug: a false positive, not novel.
    s = scoring.score_claims([scoring.Claim("GET /public/{}", "ownership", confirmed=True)], gt)
    assert (s.novel, s.fp, s.precision) == (0, 1, 0.0)


def test_excluded_endpoint_is_neither_credit_nor_penalty() -> None:
    gt = {
        "in_scope": GT["in_scope"],
        "out_of_scope": [
            {
                "challenge": "real but unlabelled",
                "endpoints": ["GET /extra/{id}"],
                "kind": "excluded",
            },
        ],
    }
    # A confirmed claim on an excluded endpoint doesn't count at all.
    s = scoring.score_claims([scoring.Claim("GET /extra/{}", "ownership", confirmed=True)], gt)
    assert (s.claims, s.tp, s.fp, s.novel) == (0, 0, 0, 0)
