import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import {
  EmptyState,
  ErrorState,
  Layout,
  PageHeader,
  Section,
  Skeleton,
} from "@/components/Layout";
import { StatusLabel } from "@/components/StatusLabel";
import { FindingDetail } from "@/components/run/FindingDetail";
import { FindingFilterTabs, FindingList } from "@/components/run/FindingList";
import { isProven, type FindingFilter } from "@/lib/findings";
import { InvariantsTable, ModelTable } from "@/components/run/ModelSections";
import { PipelineRail } from "@/components/run/PipelineRail";
import { Button } from "@/components/ui/button";
import { getRun, runReportUrl, type RunDetail as Run } from "@/lib/apiClient";
import { absoluteTime, compact, duration, inr } from "@/lib/format";
import { severityRank } from "@/lib/severity";
import { useDocumentTitle } from "@/lib/theme";
import { useRunEvents } from "@/lib/useRunEvents";

/** The raw error stays visible; this says what it means and what to do. */
function explainFailure(error: string): string | null {
  const e = error.toLowerCase();
  if (e.includes("429") || e.includes("rate limit") || e.includes("rate-limit"))
    return "The LLM provider rate-limited this run. Free tiers do this in bursts; retry in a few minutes, or set LLM_ENV=prod.";
  if (e.includes("budget"))
    return "The per-run spend cap stopped the first LLM stage. Raise LLM_BUDGET_INR to continue.";
  if (e.includes("api key") || e.includes("401") || e.includes("unauthorized"))
    return "The LLM provider rejected the API key for the configured tier. Check the key in .env.";
  if (e.includes("not a directory") || e.includes("no such file"))
    return "The target folder was not found under targets/.";
  return null;
}

function RunMeta({ run }: { run: Run }) {
  const took = duration(run.created_at, run.completed_at);
  const tokens = run.prompt_tokens + run.completion_tokens;
  const items: [string, string][] = [
    ["started", absoluteTime(run.created_at)],
    ...(took ? ([["took", took]] as [string, string][]) : []),
    ["replay", run.replay_enabled ? "live" : "off"],
    [
      "llm",
      tokens
        ? `${compact(tokens)} tok · ${inr(run.llm_cost_inr)}`
        : inr(run.llm_cost_inr),
    ],
  ];
  return (
    <div className="text-muted-foreground flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-xs">
      <StatusLabel status={run.status} />
      {items.map(([k, v]) => (
        <span key={k}>
          {k} <span className="text-foreground">{v}</span>
        </span>
      ))}
    </div>
  );
}

export default function RunDetail() {
  const { id } = useParams<{ id: string }>();
  const runId = Number(id);
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<FindingFilter>("proven");
  const [selected, setSelected] = useState<number | null>(null);
  useDocumentTitle(`Run #${id}`);

  const {
    data: run,
    isPending,
    error,
    refetch,
  } = useQuery({
    queryKey: ["run", runId],
    queryFn: () => getRun(runId),
    refetchInterval: (query) =>
      query.state.data?.status === "pending" ||
      query.state.data?.status === "running"
        ? 1500
        : false,
  });

  const events = useRunEvents(runId);
  const currentStage = [...events]
    .reverse()
    .find((e) => e.type === "stage")?.stage;

  useEffect(() => {
    const last = events.at(-1);
    if (last?.status === "completed" || last?.status === "failed") {
      void queryClient.invalidateQueries({ queryKey: ["run", runId] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
    }
  }, [events, runId, queryClient]);

  if (error) {
    return (
      <Layout>
        <ErrorState error={error} onRetry={() => void refetch()} />
      </Layout>
    );
  }

  if (isPending || !run) {
    return (
      <Layout>
        <Skeleton className="mb-6 h-14 w-80" />
        <Skeleton className="h-[86px]" />
        <Skeleton className="mt-8 h-96" />
      </Layout>
    );
  }

  const running = run.status === "pending" || run.status === "running";
  const sorted = [...run.findings].sort(
    (a, b) =>
      severityRank(a.severity) - severityRank(b.severity) ||
      a.hypothesis_index - b.hypothesis_index,
  );
  const counts = {
    proven: sorted.filter(isProven).length,
    refuted: sorted.filter((f) => !isProven(f)).length,
    all: sorted.length,
  };
  // Fall back to "all" when the chosen view would be empty, so the page never
  // shows a blank list while findings exist.
  const effective: FindingFilter = counts[filter] === 0 ? "all" : filter;
  const visible = sorted.filter((f) =>
    effective === "all"
      ? true
      : effective === "proven"
        ? isProven(f)
        : !isProven(f),
  );
  const current =
    visible.find((f) => f.hypothesis_index === selected) ??
    visible[0] ??
    undefined;
  const explanation = run.error ? explainFailure(run.error) : null;

  return (
    <Layout>
      <PageHeader
        eyebrow={
          <span>
            <Link to="/" className="hover:text-foreground">
              Runs
            </Link>{" "}
            / #{run.id}
          </span>
        }
        title={run.target_name}
        description={<RunMeta run={run} />}
        actions={
          run.status === "completed" && (
            <Button asChild size="sm" variant="outline">
              <a href={runReportUrl(run.id)} target="_blank" rel="noreferrer">
                HTML report
              </a>
            </Button>
          )
        }
      />

      {run.error && (
        <div className="border-destructive/35 mb-6 rounded-lg border px-4 py-3">
          <p className="text-destructive text-[13px] font-medium">
            {explanation ?? "The run stopped with an error."}
          </p>
          <p className="text-muted-foreground mt-1 font-mono text-[11.5px] break-words">
            {run.error}
          </p>
          {run.findings.length > 0 && (
            <p className="text-muted-foreground mt-1.5 text-xs">
              Findings completed before the error are kept below.
            </p>
          )}
        </div>
      )}

      {run.budget_reached && (
        <div className="mb-6 rounded-lg border px-4 py-3 text-[13px]">
          <span className="font-medium">Spend cap reached.</span>{" "}
          <span className="text-muted-foreground">
            A refinement round was skipped so the run stayed within its LLM
            budget. Round-one findings are complete.
          </span>
        </div>
      )}

      <PipelineRail run={run} currentStage={currentStage} />

      <Section
        title="Findings"
        meta={
          sorted.length > 0 && (
            <FindingFilterTabs
              value={effective}
              onChange={setFilter}
              counts={counts}
            />
          )
        }
      >
        {sorted.length === 0 ? (
          running ? (
            <div className="grid gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
              <Skeleton className="h-64" />
              <Skeleton className="h-64" />
            </div>
          ) : (
            <EmptyState
              title="No findings"
              hint="No hypothesis in this run reached the solver. The invariants and model below show what was considered."
            />
          )
        ) : (
          <div className="grid items-start gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
            <div className="lg:sticky lg:top-16">
              <FindingList
                findings={visible}
                hypotheses={run.hypotheses}
                selected={current?.hypothesis_index ?? null}
                onSelect={setSelected}
              />
            </div>
            {current && (
              <FindingDetail
                key={current.hypothesis_index}
                finding={current}
                hypothesis={run.hypotheses[current.hypothesis_index]}
              />
            )}
          </div>
        )}
      </Section>

      {run.invariants.length > 0 && (
        <Section
          title="Invariants"
          meta={`${run.invariants.length} inferred by the LLM, each checked by Z3`}
        >
          <InvariantsTable invariants={run.invariants} />
        </Section>
      )}

      {run.application_model && (
        <Section
          title="Application model"
          meta={`${Object.keys(run.application_model.resources).length} resources · ${run.application_model.endpoints.length} endpoints · ${run.application_model.transitions.length} transitions`}
        >
          <ModelTable model={run.application_model} />
        </Section>
      )}
    </Layout>
  );
}
