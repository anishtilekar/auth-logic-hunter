import type { ProofResult, ReplayOutcome, Verdict } from "@/lib/apiClient";

export type FindingFilter = "proven" | "refuted" | "all";

export const VERDICT_TEXT: Record<Verdict, string> = {
  sat: "violation proven",
  unsat: "refuted",
  invalid: "invalid chain",
  unsupported: "unsupported",
  unknown: "solver timeout",
};

export const REPLAY_TEXT: Record<ReplayOutcome, string> = {
  confirmed: "confirmed live",
  refuted: "app enforced rule",
  inconclusive: "inconclusive",
  error: "replay error",
};

export function isProven(f: ProofResult): boolean {
  return (
    f.severity === "critical" ||
    f.severity === "high" ||
    f.severity === "medium"
  );
}
