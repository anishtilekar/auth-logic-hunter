import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { ErrorState, Layout, PageHeader, Skeleton } from "@/components/Layout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { createRun, getMeta } from "@/lib/apiClient";
import { useDocumentTitle } from "@/lib/theme";
import { cn } from "@/lib/utils";

const STAGES = [
  ["Model", "OpenAPI spec + source scan into a state model"],
  ["Invariants", "LLM proposes the rules the app should enforce"],
  ["Hypotheses", "LLM proposes multi-step and concurrent attack chains"],
  ["Encode", "each chain becomes a bounded SMT problem"],
  ["Prove", "Z3 returns a witness, or a proof that it can't happen"],
  ["Replay", "proven chains are fired at the running app"],
] as const;

export default function NewRun() {
  useDocumentTitle("New scan");
  const meta = useQuery({ queryKey: ["meta"], queryFn: getMeta });
  const [target, setTarget] = useState<string | null>(null);
  const [replay, setReplay] = useState(true);
  const [baseUrl, setBaseUrl] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const selected = target ?? meta.data?.targets[0]?.name ?? null;
  const selectedInfo = meta.data?.targets.find((t) => t.name === selected);

  const mutation = useMutation({
    mutationFn: () =>
      createRun(selected ?? "", replay, replay && baseUrl ? baseUrl : null),
    onSuccess: async (run) => {
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await navigate(`/runs/${run.id}`);
    },
  });

  return (
    <Layout>
      <PageHeader
        eyebrow="New scan"
        title="Scan a target"
        description="The pipeline builds a model of the app, asks the LLM for rules and attack chains, and lets Z3 decide each one. Nothing is reported on the LLM's word alone."
      />

      {meta.error && (
        <ErrorState error={meta.error} onRetry={() => void meta.refetch()} />
      )}

      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_300px]">
        <form
          className="space-y-7"
          onSubmit={(e) => {
            e.preventDefault();
            mutation.mutate();
          }}
        >
          <fieldset>
            <legend className="eyebrow mb-2.5">Target</legend>
            {meta.isPending ? (
              <Skeleton className="h-32" />
            ) : (
              <div className="panel divide-y">
                {meta.data?.targets.map((t) => (
                  <label
                    key={t.name}
                    className={cn(
                      "flex cursor-pointer items-start gap-3 px-4 py-3.5 transition-colors",
                      selected === t.name
                        ? "bg-accent/60"
                        : "hover:bg-subtle/60",
                    )}
                  >
                    <input
                      type="radio"
                      name="target"
                      value={t.name}
                      checked={selected === t.name}
                      onChange={() => setTarget(t.name)}
                      className="accent-primary mt-1"
                    />
                    <span className="min-w-0">
                      <span className="font-mono text-[13px] font-medium">
                        {t.name}
                      </span>
                      {t.description && (
                        <span className="text-muted-foreground block text-[13px]">
                          {t.description}
                        </span>
                      )}
                    </span>
                  </label>
                ))}
              </div>
            )}
          </fieldset>

          <fieldset className="space-y-3">
            <legend className="eyebrow mb-2.5">Replay</legend>
            <label className="flex cursor-pointer items-start gap-3">
              <input
                type="checkbox"
                checked={replay}
                onChange={(e) => setReplay(e.target.checked)}
                className="accent-primary mt-1"
              />
              <span>
                <span className="font-medium">
                  Replay proven chains against the running app
                </span>
                <span className="text-muted-foreground block text-[13px]">
                  Sends real requests. Uses throwaway accounts where the app
                  needs logins.
                </span>
              </span>
            </label>
            {replay && (
              <div className="pl-7">
                <label
                  htmlFor="base-url"
                  className="text-muted-foreground mb-1 block text-xs"
                >
                  Base URL
                </label>
                <Input
                  id="base-url"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder={
                    selectedInfo?.replay_base_url ?? "http://localhost:8080"
                  }
                  className="max-w-sm font-mono text-[13px]"
                />
              </div>
            )}
          </fieldset>

          {mutation.isError && (
            <p className="text-destructive text-[13px]">
              {mutation.error.message}
            </p>
          )}

          <div className="flex items-center gap-4 border-t pt-5">
            <Button type="submit" disabled={mutation.isPending || !selected}>
              {mutation.isPending ? "Starting…" : "Start scan"}
            </Button>
            {meta.data && (
              <span className="text-muted-foreground font-mono text-xs">
                {meta.data.llm_model} · up to {meta.data.hypothesis_rounds}{" "}
                rounds · hard cap ₹{meta.data.budget_inr.toFixed(0)}
              </span>
            )}
          </div>
        </form>

        <aside>
          <div className="eyebrow mb-2.5">What runs</div>
          <ol className="panel divide-y">
            {STAGES.map(([name, what], i) => (
              <li key={name} className="flex gap-3 px-4 py-2.5">
                <span className="num text-muted-foreground text-xs leading-5">
                  {i + 1}
                </span>
                <span className="text-[13px] leading-5">
                  <span className="font-medium">{name}</span>
                  <span className="text-muted-foreground"> · {what}</span>
                </span>
              </li>
            ))}
          </ol>
        </aside>
      </div>
    </Layout>
  );
}
