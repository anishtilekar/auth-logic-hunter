import type { ReactNode } from "react";
import { SeverityBadge } from "@/components/SeverityBadge";
import type {
  Hypothesis,
  ProofResult,
  ReplayResult,
  Verdict,
} from "@/lib/apiClient";
import { REPLAY_TEXT, VERDICT_TEXT } from "@/lib/findings";
import { SEVERITY_COLOR, isSeverity } from "@/lib/severity";
import { cn } from "@/lib/utils";

const VERDICT_SENTENCE: Record<Verdict, string> = {
  sat: "Z3 found an execution of this chain that breaks the invariant.",
  unsat: "Z3 proved that no execution of this chain can break the invariant.",
  invalid:
    "The chain does not bind to the application model (unknown endpoint or reference).",
  unsupported: "This invariant kind has no predicate encoding yet.",
  unknown: "The solver gave up before reaching a verdict.",
};

function Block({
  title,
  meta,
  children,
}: {
  title: string;
  meta?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="border-t px-5 py-4">
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h3 className="eyebrow">{title}</h3>
        {meta && (
          <span className="text-muted-foreground font-mono text-[11px]">
            {meta}
          </span>
        )}
      </div>
      {children}
    </div>
  );
}

function StatusCode({
  status,
  error,
}: {
  status: number | null;
  error: string | null;
}) {
  if (error) return <span className="text-destructive">{error}</span>;
  if (status === null) return <span className="text-muted-foreground">–</span>;
  const tone =
    status < 300
      ? "text-ok"
      : status < 500
        ? "text-sev-high"
        : "text-destructive";
  return <span className={tone}>{status}</span>;
}

function ReplayEvidence({ replay }: { replay: ReplayResult }) {
  return (
    <>
      <p className="text-[13px]">{replay.reason}</p>
      <div className="mt-3 overflow-x-auto rounded-md border">
        <table className="w-full font-mono text-[11.5px]">
          <thead className="text-muted-foreground bg-subtle/60">
            <tr>
              <th className="px-3 py-1.5 text-left font-medium">#</th>
              <th className="px-3 py-1.5 text-left font-medium">actor</th>
              <th className="px-3 py-1.5 text-left font-medium">request</th>
              <th className="px-3 py-1.5 text-right font-medium">status</th>
              <th className="px-3 py-1.5 text-right font-medium">ms</th>
            </tr>
          </thead>
          <tbody>
            {replay.steps.map((s) => (
              <tr
                key={`${s.step}-${s.started_offset_ms ?? ""}`}
                className={cn(
                  "border-t",
                  replay.violating_steps.includes(s.step) &&
                    "bg-sev-critical/8",
                )}
              >
                <td className="text-muted-foreground px-3 py-1.5">{s.step}</td>
                <td className="px-3 py-1.5">{s.actor}</td>
                <td className="px-3 py-1.5 break-all">
                  <span className="text-muted-foreground">{s.method} </span>
                  {s.url.replace(replay.base_url, "")}
                  {s.race_group !== null && (
                    <span className="text-muted-foreground">
                      {" "}
                      · race {s.race_group}
                      {s.started_offset_ms !== null &&
                        ` +${s.started_offset_ms.toFixed(2)}ms`}
                    </span>
                  )}
                </td>
                <td className="px-3 py-1.5 text-right">
                  <StatusCode status={s.status} error={s.error} />
                </td>
                <td className="text-muted-foreground px-3 py-1.5 text-right">
                  {s.elapsed_ms.toFixed(0)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {replay.enforced_endpoints.length > 0 && (
        <p className="text-muted-foreground mt-2 text-xs">
          Observed enforcing the rule, so later rounds skip chains through:{" "}
          <span className="font-mono">
            {replay.enforced_endpoints.join(", ")}
          </span>
        </p>
      )}
    </>
  );
}

export function FindingDetail({
  finding,
  hypothesis,
}: {
  finding: ProofResult;
  hypothesis?: Hypothesis;
}) {
  const violating = new Set(finding.witness?.violating_steps ?? []);
  const color = isSeverity(finding.severity)
    ? SEVERITY_COLOR[finding.severity]
    : undefined;

  return (
    <article className="panel overflow-hidden">
      <header className="px-5 pt-4 pb-4">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={finding.severity} />
          <span className="text-muted-foreground font-mono text-xs">
            {hypothesis?.resource ?? "unknown resource"}
            {finding.invariant_kind && ` · ${finding.invariant_kind}`}
            {` · chain #${finding.hypothesis_index + 1}`}
          </span>
        </div>
        <p className="mt-2.5 text-[15px] leading-snug font-medium">
          {finding.invariant_statement ?? "No matching invariant"}
        </p>
        {hypothesis?.expected_violation && (
          <p className="text-muted-foreground mt-1.5 text-[13px]">
            {hypothesis.expected_violation}
          </p>
        )}
      </header>

      {hypothesis && (
        <Block
          title="Attack chain"
          meta={`${hypothesis.steps.length} requests`}
        >
          <ol className="space-y-px">
            {hypothesis.steps.map((step) => {
              const hit = violating.has(step.step);
              return (
                <li
                  key={step.step}
                  className={cn(
                    "grid grid-cols-[1.5rem_5.5rem_minmax(0,1fr)] gap-x-3 rounded-sm border-l-2 py-1.5 pr-2 pl-2",
                    hit ? "bg-subtle" : "border-transparent",
                  )}
                  style={hit ? { borderLeftColor: color } : undefined}
                >
                  <span className="num text-muted-foreground text-xs leading-5">
                    {step.step}
                  </span>
                  <span className="truncate font-mono text-xs leading-5">
                    {step.actor}
                  </span>
                  <span className="min-w-0">
                    <span className="block font-mono text-xs leading-5 break-all">
                      {step.endpoint_key}
                      {step.race_group !== null && (
                        <span className="text-link">
                          {" "}
                          ∥ race {step.race_group}
                        </span>
                      )}
                    </span>
                    <span className="text-muted-foreground block text-[12.5px]">
                      {step.description}
                    </span>
                  </span>
                </li>
              );
            })}
          </ol>
        </Block>
      )}

      <Block
        title="Proof"
        meta={`z3 · ${VERDICT_TEXT[finding.verdict]} · ${finding.solve_time_ms.toFixed(1)} ms`}
      >
        <p className="text-[13px]">{VERDICT_SENTENCE[finding.verdict]}</p>
        {finding.witness && finding.witness.narrative.length > 0 && (
          <pre className="bg-subtle/70 mt-2.5 overflow-x-auto rounded-md px-3 py-2.5 font-mono text-[11.5px] leading-relaxed whitespace-pre-wrap">
            {finding.witness.narrative.join("\n")}
            {finding.witness.order.length > 0 &&
              !finding.witness.narrative.some((l) =>
                l.toLowerCase().includes("interleaving"),
              ) &&
              `\ninterleaving: ${finding.witness.order.join(" < ")}`}
          </pre>
        )}
        {finding.reason && (
          <p className="text-muted-foreground mt-2 text-[12.5px]">
            {finding.reason}
          </p>
        )}
        {finding.unsat_core.length > 0 && (
          <p className="text-muted-foreground mt-2 font-mono text-[11.5px]">
            unsat core: {finding.unsat_core.join(", ")}
          </p>
        )}
      </Block>

      {finding.replay && (
        <Block
          title="Replay"
          meta={`${REPLAY_TEXT[finding.replay.outcome]} · ${finding.replay.base_url}`}
        >
          <ReplayEvidence replay={finding.replay} />
        </Block>
      )}

      {finding.smtlib && (
        <details className="group border-t">
          <summary className="eyebrow hover:text-foreground cursor-pointer px-5 py-3 select-none">
            SMT-LIB problem
          </summary>
          <pre className="bg-subtle/60 max-h-80 overflow-auto border-t px-5 py-3 font-mono text-[11px] leading-relaxed">
            {finding.smtlib}
          </pre>
        </details>
      )}
    </article>
  );
}
