import { SeverityDot } from "@/components/SeverityBadge";
import type { Hypothesis, ProofResult } from "@/lib/apiClient";
import { SEVERITY_LABEL, isSeverity } from "@/lib/severity";
import { cn } from "@/lib/utils";
import { REPLAY_TEXT, VERDICT_TEXT, type FindingFilter } from "@/lib/findings";

export function FindingFilterTabs({
  value,
  onChange,
  counts,
}: {
  value: FindingFilter;
  onChange: (f: FindingFilter) => void;
  counts: Record<FindingFilter, number>;
}) {
  const tabs: [FindingFilter, string][] = [
    ["proven", "Proven"],
    ["refuted", "Refuted"],
    ["all", "All"],
  ];
  return (
    <div role="tablist" className="bg-subtle inline-flex rounded-md p-0.5">
      {tabs.map(([key, label]) => (
        <button
          key={key}
          role="tab"
          type="button"
          aria-selected={value === key}
          onClick={() => onChange(key)}
          className={cn(
            "rounded-[3px] px-2.5 py-1 text-xs transition-colors",
            value === key
              ? "bg-panel text-foreground shadow-[0_0_0_1px_var(--border)]"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {label}{" "}
          <span className="num text-muted-foreground">{counts[key]}</span>
        </button>
      ))}
    </div>
  );
}

export function FindingList({
  findings,
  hypotheses,
  selected,
  onSelect,
}: {
  findings: ProofResult[];
  hypotheses: Hypothesis[];
  selected: number | null;
  onSelect: (hypothesisIndex: number) => void;
}) {
  return (
    <ul className="panel divide-y overflow-hidden">
      {findings.map((f) => {
        const active = f.hypothesis_index === selected;
        const hyp = hypotheses[f.hypothesis_index];
        return (
          <li key={f.hypothesis_index}>
            <button
              type="button"
              onClick={() => onSelect(f.hypothesis_index)}
              aria-current={active}
              className={cn(
                "block w-full px-4 py-3 text-left transition-colors",
                active ? "bg-accent/70" : "hover:bg-subtle/70",
              )}
            >
              <div className="flex items-center gap-2">
                {isSeverity(f.severity) && (
                  <SeverityDot severity={f.severity} />
                )}
                <span className="font-mono text-[11px] font-semibold tracking-wide uppercase">
                  {isSeverity(f.severity)
                    ? SEVERITY_LABEL[f.severity]
                    : f.severity}
                </span>
                <span className="text-muted-foreground truncate font-mono text-[11px]">
                  {hyp?.resource}
                  {f.invariant_kind && ` · ${f.invariant_kind}`}
                </span>
                <span className="num text-muted-foreground ml-auto text-[11px]">
                  #{f.hypothesis_index + 1}
                </span>
              </div>
              <p className="mt-1 line-clamp-2 text-[13px] leading-snug">
                {f.invariant_statement ?? "No matching invariant"}
              </p>
              <p className="text-muted-foreground mt-1 font-mono text-[11px]">
                {VERDICT_TEXT[f.verdict]}
                {f.replay && ` · ${REPLAY_TEXT[f.replay.outcome]}`}
                {hyp && ` · ${hyp.steps.length} steps`}
              </p>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
