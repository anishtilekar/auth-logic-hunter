import { Check } from "lucide-react";
import type { RunDetail } from "@/lib/apiClient";
import { cn } from "@/lib/utils";

/** Backend stage events, mapped onto the six stages of the method. `solving`
 * covers both encoding and proving; `refining` re-enters Stage 3. */
const STAGE_INDEX: Record<string, number> = {
  invariants: 1,
  hypotheses: 2,
  refining: 2,
  solving: 4,
  replaying: 5,
};

type State = "done" | "active" | "waiting" | "skipped" | "failed";

export function PipelineRail({
  run,
  currentStage,
}: {
  run: RunDetail;
  currentStage?: string;
}) {
  const model = run.application_model;
  const proven = run.findings.filter((f) => f.verdict === "sat").length;
  const confirmed = run.findings.filter(
    (f) => f.replay?.outcome === "confirmed",
  ).length;
  const running = run.status === "pending" || run.status === "running";

  // Without live events (a page opened mid-run, or a finished run), infer
  // progress from what has been persisted.
  const inferred = run.findings.length
    ? 4
    : run.hypotheses.length
      ? 3
      : run.invariants.length
        ? 2
        : model
          ? 1
          : 0;
  const active = running
    ? currentStage
      ? (STAGE_INDEX[currentStage] ?? inferred)
      : inferred
    : -1;

  const stages: { label: string; value: string; note: string }[] = [
    {
      label: "Model",
      value: model ? `${Object.keys(model.resources).length}` : "–",
      note: model
        ? `resources · ${model.endpoints.length} endpoints`
        : "resources",
    },
    {
      label: "Invariants",
      value: `${run.invariants.length || "–"}`,
      note: "rules inferred",
    },
    {
      label: "Hypotheses",
      value: `${run.hypotheses.length || "–"}`,
      note: "attack chains",
    },
    {
      label: "Encode",
      value: `${run.findings.length || "–"}`,
      note: "SMT problems",
    },
    {
      label: "Prove",
      value: run.findings.length ? `${proven}` : "–",
      note: "satisfiable (Z3)",
    },
    {
      label: "Replay",
      value: run.replay_enabled
        ? run.findings.length
          ? `${confirmed}`
          : "–"
        : "off",
      note: run.replay_enabled ? "confirmed live" : "not requested",
    },
  ];

  function stateOf(i: number): State {
    if (i === 5 && !run.replay_enabled) return "skipped";
    if (running)
      return i < active ? "done" : i === active ? "active" : "waiting";
    if (run.status === "failed") {
      const reached = inferred;
      return i < reached ? "done" : i === reached ? "failed" : "waiting";
    }
    return "done";
  }

  return (
    <ol className="panel grid grid-cols-3 md:grid-cols-6">
      {stages.map((stage, i) => {
        const state = stateOf(i);
        return (
          <li
            key={stage.label}
            className={cn(
              "relative border-b px-4 py-3 md:border-r md:border-b-0 md:last:border-r-0",
              state === "waiting" && "opacity-45",
            )}
          >
            {state === "active" && (
              <span className="bg-link absolute inset-x-0 top-0 h-0.5 animate-pulse" />
            )}
            <div className="flex items-center gap-1.5">
              <span className="num text-muted-foreground text-[11px]">
                {i + 1}
              </span>
              <span className="text-[12.5px] font-medium">{stage.label}</span>
              {state === "done" && (
                <Check className="text-ok ml-auto size-3.5" />
              )}
              {state === "failed" && (
                <span className="text-destructive ml-auto font-mono text-[11px]">
                  stopped
                </span>
              )}
              {state === "active" && (
                <span className="text-link ml-auto font-mono text-[11px]">
                  {currentStage === "refining" ? "round 2" : "running"}
                </span>
              )}
            </div>
            <div className="num mt-1.5 text-[19px] leading-none">
              {stage.value}
            </div>
            <div className="text-muted-foreground mt-1 truncate text-[11.5px]">
              {stage.note}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
