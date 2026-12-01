"""`authhunter scan` with the LLM stages stubbed: reports are written, and the
exit code follows --fail-on so CI can gate on it."""

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from app.api.report import render_markdown
from app.cli import main as cli_main
from app.cli.main import EXIT_ERROR, EXIT_FINDINGS, app
from app.pipeline import orchestrator
from tests.pipeline.solver_fixtures import BOLA, INVARIANTS, MODEL, SAME_ACTOR

runner = CliRunner()


@pytest.fixture
def stubbed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    target = tmp_path / "fixture-app"
    (target / "openapi-spec").mkdir(parents=True)
    monkeypatch.setattr(orchestrator, "build_application_model", lambda _dir: MODEL)
    monkeypatch.setattr(orchestrator, "extract_invariants", lambda _model: INVARIANTS)
    monkeypatch.setattr(
        orchestrator,
        "generate_hypotheses",
        lambda _m, _i, refuted=None: [SAME_ACTOR, BOLA] if refuted is None else [],
    )
    return target


def test_scan_writes_reports_and_fails_on_medium(stubbed: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    result = runner.invoke(
        app,
        [
            "scan",
            "--target", str(stubbed),
            "--html", str(out / "r.html"),
            "--md", str(out / "r.md"),
            "--json", str(out / "r.json"),
            "--fail-on", "medium",
            "--quiet",
        ],
    )  # fmt: skip
    assert result.exit_code == EXIT_FINDINGS, result.output
    data = json.loads((out / "r.json").read_text(encoding="utf-8"))
    assert [f["severity"] for f in data["findings"]] == ["info", "medium"]
    assert data["summary"]["proven"] == 1
    assert "<html" in (out / "r.html").read_text(encoding="utf-8")
    assert "Proven findings" in (out / "r.md").read_text(encoding="utf-8")


def test_unreplayed_proof_does_not_fail_default_gate(stubbed: Path) -> None:
    # Default gate is "high": a proof nobody replayed is medium, so it passes.
    result = runner.invoke(app, ["scan", "--target", str(stubbed), "--quiet"])
    assert result.exit_code == 0, result.output


def test_fail_on_none_never_fails(stubbed: Path) -> None:
    result = runner.invoke(app, ["scan", "--target", str(stubbed), "--fail-on", "none", "-q"])
    assert result.exit_code == 0


def test_unknown_target_is_an_error() -> None:
    result = runner.invoke(app, ["scan", "--target", "no-such-target", "-q"])
    assert result.exit_code == EXIT_ERROR


def test_markdown_escapes_model_text() -> None:
    run: dict[str, Any] = {
        "target_name": "t|<b>x</b>",
        "invariants": [],
        "hypotheses": [{"steps": [{"step": 1, "actor": "a`b", "endpoint_key": "GET /x|y"}]}],
        "findings": [
            {
                "verdict": "sat",
                "invariant_kind": "ownership",
                "hypothesis_index": 0,
                "invariant_statement": "<script>alert(1)</script> | ok",
            }
        ],
    }
    out = render_markdown(run)
    assert "<script>" not in out and "<b>" not in out
    assert "\\|" in out and "\\`" in out


def test_dry_run_estimates_cost_without_any_llm_call(
    stubbed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("dry run must not call the LLM")

    monkeypatch.setattr(orchestrator, "extract_invariants", boom)
    monkeypatch.setattr(cli_main, "build_application_model", lambda _dir: MODEL)
    result = runner.invoke(app, ["scan", "--target", str(stubbed), "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "estimated cost" in result.output and "₹" in result.output
