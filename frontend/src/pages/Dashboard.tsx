import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router";
import {
  EmptyState,
  ErrorState,
  Layout,
  PageHeader,
  Section,
  Skeleton,
} from "@/components/Layout";
import { SeverityBar, SeverityDot } from "@/components/SeverityBadge";
import { Button } from "@/components/ui/button";
import { StatusLabel } from "@/components/StatusLabel";
import { listRuns, type RunSummary } from "@/lib/apiClient";
import { duration, inr, relativeTime } from "@/lib/format";
import { SEVERITY_LABEL, SEVERITY_ORDER } from "@/lib/severity";
import { useDocumentTitle } from "@/lib/theme";

function totals(runs: RunSummary[]) {
  const counts: Record<string, number> = {};
  for (const run of runs) {
    for (const [sev, n] of Object.entries(run.severity_counts))
      counts[sev] = (counts[sev] ?? 0) + n;
  }
  return counts;
}

function Metric({
  label,
  value,
  note,
}: {
  label: string;
  value: string | number;
  note?: string;
}) {
  return (
    <div className="px-5 py-4">
      <div className="eyebrow">{label}</div>
      <div className="num mt-1 text-[26px] leading-none font-medium">
        {value}
      </div>
      {note && (
        <div className="text-muted-foreground mt-1.5 text-xs">{note}</div>
      )}
    </div>
  );
}

function Overview({ runs }: { runs: RunSummary[] }) {
  const counts = totals(runs);
  const confirmed = (counts.critical ?? 0) + (counts.high ?? 0);
  const proven = confirmed + (counts.medium ?? 0);
  const spend = runs.reduce((sum, r) => sum + (r.llm_cost_inr ?? 0), 0);
  return (
    <div className="panel">
      <div className="grid grid-cols-2 divide-y md:grid-cols-4 md:divide-x md:divide-y-0">
        <Metric
          label="Runs"
          value={runs.length}
          note={`${runs.filter((r) => r.status === "completed").length} completed`}
        />
        <Metric
          label="Proven violations"
          value={proven}
          note="Z3 found a violating execution"
        />
        <Metric
          label="Replay-confirmed"
          value={confirmed}
          note="reproduced on the running app"
        />
        <Metric label="LLM spend" value={inr(spend)} note="across all runs" />
      </div>
      <div className="border-t px-5 py-4">
        <SeverityBar counts={counts} className="h-2" />
        <div className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1">
          {SEVERITY_ORDER.filter((s) => counts[s]).map((s) => (
            <span
              key={s}
              className="text-muted-foreground inline-flex items-center gap-1.5 text-xs"
            >
              <SeverityDot severity={s} />
              {SEVERITY_LABEL[s]}
              <span className="num text-foreground">{counts[s]}</span>
            </span>
          ))}
          {Object.keys(counts).length === 0 && (
            <span className="text-muted-foreground text-xs">
              No findings yet.
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

function RunsTable({ runs }: { runs: RunSummary[] }) {
  const navigate = useNavigate();
  return (
    <div className="panel overflow-x-auto">
      <table className="w-full min-w-[760px] text-left">
        <thead>
          <tr className="text-muted-foreground border-b font-mono text-[11px] tracking-wide uppercase">
            <th className="py-2.5 pr-3 pl-5 font-medium">Run</th>
            <th className="px-3 font-medium">Target</th>
            <th className="px-3 font-medium">Status</th>
            <th className="w-[26%] px-3 font-medium">Findings</th>
            <th className="px-3 font-medium">Replay</th>
            <th className="px-3 text-right font-medium">Cost</th>
            <th className="px-3 text-right font-medium">Time</th>
            <th className="py-2.5 pr-5 pl-3 text-right font-medium">Started</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const total = Object.values(run.severity_counts).reduce(
              (a, b) => a + b,
              0,
            );
            const proven =
              (run.severity_counts.critical ?? 0) +
              (run.severity_counts.high ?? 0) +
              (run.severity_counts.medium ?? 0);
            return (
              <tr
                key={run.id}
                onClick={() => void navigate(`/runs/${run.id}`)}
                className="hover:bg-subtle/70 cursor-pointer border-b last:border-b-0"
              >
                <td className="py-2.5 pr-3 pl-5">
                  <Link
                    to={`/runs/${run.id}`}
                    className="num text-link hover:underline"
                    onClick={(e) => e.stopPropagation()}
                  >
                    #{run.id}
                  </Link>
                </td>
                <td className="px-3 font-medium">{run.target_name}</td>
                <td className="px-3">
                  <StatusLabel status={run.status} />
                </td>
                <td className="px-3">
                  <div className="flex items-center gap-3">
                    <SeverityBar
                      counts={run.severity_counts}
                      className="h-1.5 w-28"
                    />
                    <span className="text-muted-foreground num text-xs whitespace-nowrap">
                      {total === 0 ? "none" : `${proven} proven / ${total}`}
                    </span>
                  </div>
                </td>
                <td className="text-muted-foreground px-3 font-mono text-xs">
                  {run.replay_enabled ? "live" : "off"}
                </td>
                <td className="num px-3 text-right text-xs">
                  {inr(run.llm_cost_inr)}
                </td>
                <td className="num text-muted-foreground px-3 text-right text-xs">
                  {duration(run.created_at, run.completed_at) ?? "–"}
                </td>
                <td
                  className="text-muted-foreground py-2.5 pr-5 pl-3 text-right text-xs whitespace-nowrap"
                  title={new Date(run.created_at).toLocaleString()}
                >
                  {relativeTime(run.created_at)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function Dashboard() {
  useDocumentTitle("Runs");
  const {
    data: runs,
    isPending,
    error,
    refetch,
  } = useQuery({
    queryKey: ["runs"],
    queryFn: listRuns,
    // Keep the list live while a run is in flight, without hammering when idle.
    refetchInterval: (query) =>
      query.state.data?.some(
        (r) => r.status === "pending" || r.status === "running",
      )
        ? 2000
        : false,
  });

  return (
    <Layout>
      <PageHeader
        title="Runs"
        description="Each finding is decided by the Z3 solver against a model of the app, then replayed against the running app where possible. Refuted hypotheses stay visible: a rule shown to hold is a result too."
        actions={
          <Button asChild size="sm">
            <Link to="/runs/new">New scan</Link>
          </Button>
        }
      />

      {error && <ErrorState error={error} onRetry={() => void refetch()} />}

      {isPending && (
        <div className="space-y-4">
          <Skeleton className="h-[164px]" />
          <Skeleton className="h-64" />
        </div>
      )}

      {runs && runs.length === 0 && (
        <EmptyState
          title="No runs yet"
          hint="Start with seeded-race for the race-condition demo (about a minute), or crapi for the full multi-service target."
          action={
            <Button asChild size="sm" className="mt-1">
              <Link to="/runs/new">Start the first scan</Link>
            </Button>
          }
        />
      )}

      {runs && runs.length > 0 && (
        <>
          <Overview runs={runs} />
          <Section
            title="History"
            meta={`${runs.length} run${runs.length === 1 ? "" : "s"}`}
          >
            <RunsTable runs={runs} />
          </Section>
        </>
      )}
    </Layout>
  );
}
