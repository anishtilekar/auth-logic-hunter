"""Turn each tool's raw output into comparable claims and score them against
ground_truth.json.

A *claim* is (endpoint, kind): "this endpoint violates this kind of rule".
Claims are de-duplicated per run, so a tool can't raise its precision by
repeating one correct claim. Scoring per run:

  TP       claim matches an in-scope ground-truth bug (endpoint + kind)
  novel    no ground-truth match, but the claim was confirmed by replaying it
           against the live app (an observed violation, not a guess)
  FP       anything else the tool reported
  recall   ground-truth bugs matched / in-scope ground-truth bugs
  precision (TP + novel) / claims

Semgrep reports file/line findings rather than endpoints, so it is scored by
location: a hit inside a bug's handler span counts (see score_semgrep).
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
REPORTED = {"critical", "high", "medium"}

# CWEs that describe the bug classes in scope: access control, IDOR, mass
# assignment, and race conditions / TOCTOU.
AUTHZ_CWES = {
    "CWE-284",
    "CWE-285",
    "CWE-639",
    "CWE-862",
    "CWE-863",
    "CWE-915",
    "CWE-362",
    "CWE-367",
}


def load_ground_truth(path: Path = EVAL_DIR / "ground_truth.json") -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))["targets"]


def normalize_endpoint(key: str) -> str:
    """'get /a/{vehicleId}/b/' -> 'GET /a/{}/b'. Parameter names differ between
    tools and specs; their position is what identifies the endpoint."""
    parts = key.strip().split(None, 1)
    if len(parts) != 2:
        return key.strip()
    method, path = parts
    path = re.sub(r"\{[^}]*\}", "{}", path.split("?")[0]).rstrip("/") or "/"
    return f"{method.upper()} {path}"


@dataclass(frozen=True)
class Claim:
    endpoint: str
    kind: str
    confirmed: bool = False


def claims_from_ours(run: dict[str, Any]) -> list[Claim]:
    """A finding is a claim when it is reported (proven and not refuted by
    replay). Its endpoints are the witness's violating steps: the requests
    where the rule actually breaks, not the setup requests before them."""
    hypotheses = run.get("hypotheses") or []
    # Findings stored before invariant_kind existed carry only the statement;
    # recover the kind from the run's own invariants.
    kind_by_statement = {
        (inv.get("statement") or "").strip(): inv.get("kind") or ""
        for inv in run.get("invariants") or []
    }
    claims: list[Claim] = []
    for f in run.get("findings") or []:
        if f.get("severity") not in REPORTED:
            continue
        idx = f.get("hypothesis_index")
        if not isinstance(idx, int) or idx >= len(hypotheses):
            continue
        steps = hypotheses[idx].get("steps") or []
        violating = set((f.get("witness") or {}).get("violating_steps") or [])
        chosen = [s for s in steps if s.get("step") in violating] or steps[-1:]
        confirmed = (f.get("replay") or {}).get("outcome") == "confirmed"
        kind = f.get("invariant_kind") or kind_by_statement.get(
            (f.get("invariant_statement") or "").strip(), ""
        )
        for s in chosen:
            claims.append(Claim(normalize_endpoint(s["endpoint_key"]), kind, confirmed))
    return claims


def claims_from_llm_only(run: dict[str, Any]) -> list[Claim]:
    return [
        Claim(normalize_endpoint(v["endpoint_key"]), v.get("kind") or "")
        for v in run.get("vulnerabilities") or []
    ]


def _dedupe(claims: list[Claim]) -> list[Claim]:
    """One claim per (endpoint, kind); confirmed if any copy was confirmed."""
    merged: dict[tuple[str, str], bool] = {}
    for c in claims:
        merged[(c.endpoint, c.kind)] = merged.get((c.endpoint, c.kind), False) or c.confirmed
    return [Claim(e, k, conf) for (e, k), conf in merged.items()]


@dataclass
class RunScore:
    claims: int = 0
    tp: int = 0
    novel: int = 0
    fp: int = 0
    found: list[str] = field(default_factory=list)
    confirmed_found: list[str] = field(default_factory=list)
    in_scope: int = 0

    @property
    def recall(self) -> float:
        return len(self.found) / self.in_scope if self.in_scope else 0.0

    @property
    def precision(self) -> float | None:
        return (self.tp + self.novel) / self.claims if self.claims else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "claims": self.claims,
            "tp": self.tp,
            "novel_confirmed": self.novel,
            "fp": self.fp,
            "found": self.found,
            "confirmed_found": self.confirmed_found,
            "recall": round(self.recall, 3),
            "precision": None if self.precision is None else round(self.precision, 3),
        }


def score_claims(claims: list[Claim], ground_truth: dict[str, Any]) -> RunScore:
    bugs = ground_truth["in_scope"]
    index = [
        (
            {normalize_endpoint(e) for e in bug["endpoints"]},
            set(bug["classes"]),
            bug["id"],
        )
        for bug in bugs
    ]
    # Out-of-scope endpoints, by how a finding on them is treated:
    #  non_bug  -> false positive (a public resource, or a control that returns
    #              2xx without a real violation). The default for a listed endpoint.
    #  excluded -> ignored entirely: a real bug the frozen in-scope set didn't list
    #              and that doesn't distinguish builds, so counting it would give
    #              post-hoc credit.
    known_non_bug, excluded = set(), set()
    for entry in ground_truth.get("out_of_scope", []):
        bucket = excluded if entry.get("kind") == "excluded" else known_non_bug
        bucket.update(normalize_endpoint(e) for e in entry.get("endpoints", []))
    score = RunScore(in_scope=len(bugs))
    for claim in _dedupe(claims):
        if claim.endpoint in excluded:
            continue  # neither credit nor penalty
        score.claims += 1
        hit = next(
            (
                bug_id
                for eps, kinds, bug_id in index
                if claim.endpoint in eps and claim.kind in kinds
            ),
            None,
        )
        if hit:
            score.tp += 1
            if hit not in score.found:
                score.found.append(hit)
            if claim.confirmed and hit not in score.confirmed_found:
                score.confirmed_found.append(hit)
        elif claim.endpoint in known_non_bug:
            score.fp += 1  # reported a documented non-bug
        elif claim.confirmed:
            score.novel += 1
        else:
            score.fp += 1
    return score


def score_semgrep(results: list[dict[str, Any]], ground_truth: dict[str, Any]) -> dict[str, Any]:
    """Line-level: an access-control-class result (by CWE) inside a bug's
    handler span counts as finding that bug; access-control results elsewhere
    are false positives; other classes (injection, crypto, ...) are reported
    separately and not scored, since they target different bugs."""
    bugs = ground_truth["in_scope"]
    authz, other = [], []
    for r in results:
        cwes = r.get("extra", {}).get("metadata", {}).get("cwe") or []
        cwes = [cwes] if isinstance(cwes, str) else cwes
        ids = {c.split(":")[0].strip() for c in cwes}
        # Injection rules sometimes list CWE-915 too; they target a different bug.
        is_authz = bool(ids & AUTHZ_CWES) and "injection" not in r.get("check_id", "")
        (authz if is_authz else other).append(r)

    def rel(path: str) -> str:
        p = path.replace("\\", "/")
        return p.split("/src/", 1)[1] if p.startswith("/src/") else p.lstrip("./")

    found: list[str] = []
    tp = 0
    for r in authz:
        path = rel(r.get("path", ""))
        line = int(r.get("start", {}).get("line", 0))
        hit = next(
            (
                b["id"]
                for b in bugs
                for file, first, last in b["handler_spans"]
                if path == file and first <= line <= last
            ),
            None,
        )
        if hit:
            tp += 1
            if hit not in found:
                found.append(hit)
    claims = len(authz)
    return {
        "claims": claims,
        "tp": tp,
        "novel_confirmed": 0,
        "fp": claims - tp,
        "found": found,
        "confirmed_found": [],
        "recall": round(len(found) / len(bugs), 3) if bugs else 0.0,
        "precision": round(tp / claims, 3) if claims else None,
        "other_class_results": len(other),
    }
