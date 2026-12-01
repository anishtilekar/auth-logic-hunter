"""Paired evaluation on seeded-authz, checked against the labels file.

No LLM: hand-written chains go through Z3 and a live replay against the
vulnerable build and the fixed build of the same service. The assertions come
from eval/benchmark/seeded-authz.labels.json, not from what the tool happened to output.
"""

import asyncio
import importlib.util
import json
import sys
from typing import Any

import pytest

from app.core.paths import get_repo_root

ROOT = get_repo_root()
_spec = importlib.util.spec_from_file_location("eval_paired", ROOT / "eval" / "paired_replay.py")
assert _spec and _spec.loader
paired = importlib.util.module_from_spec(_spec)
sys.modules["eval_paired"] = paired
_spec.loader.exec_module(paired)

_LABELS_FILE = ROOT / "eval" / "benchmark" / "seeded-authz.labels.json"
LABELS: dict[str, Any] = json.loads(_LABELS_FILE.read_text("utf-8"))
BUGS = {b["id"] for b in LABELS["bugs"]}
CONTROLS = {c["id"] for c in LABELS["controls"]}
LIMITED = {k["id"] for k in LABELS["known_tool_limitations"]}


@pytest.fixture(scope="module")
def rows() -> list[dict[str, Any]]:
    return asyncio.run(paired.run_all())


def _reported(rows: list[dict[str, Any]], build: str) -> set[str]:
    return {r["case"] for r in rows if r["build"] == build and r["reported"]}


def test_every_provable_bug_is_confirmed_on_the_vulnerable_build(
    rows: list[dict[str, Any]],
) -> None:
    assert _reported(rows, "vulnerable") >= BUGS - LIMITED


def test_nothing_is_reported_on_the_fixed_build(rows: list[dict[str, Any]]) -> None:
    assert _reported(rows, "fixed") == set()


def test_controls_are_never_reported_in_either_build(rows: list[dict[str, Any]]) -> None:
    assert not {r["case"] for r in rows if r["reported"]} & CONTROLS


def test_z3_alone_cannot_tell_fixed_from_vulnerable(rows: list[dict[str, Any]]) -> None:
    # The proof is about the model, which is identical for both builds: replay is
    # what separates them, so it must be doing real work.
    by = {(r["case"], r["build"]): r for r in rows}
    for case in BUGS - LIMITED:
        assert by[(case, "vulnerable")]["z3"] == by[(case, "fixed")]["z3"] == "sat"


def test_known_limitation_is_reported_as_unsupported_not_faked(rows: list[dict[str, Any]]) -> None:
    for r in rows:
        if r["case"] in LIMITED:
            assert r["z3"] == "unsupported" and not r["reported"]
