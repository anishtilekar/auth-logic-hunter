import type { ApplicationModel, SecurityInvariant } from "@/lib/apiClient";

export function InvariantsTable({
  invariants,
}: {
  invariants: SecurityInvariant[];
}) {
  return (
    <div className="panel overflow-x-auto">
      <table className="w-full min-w-[680px] text-left">
        <thead>
          <tr className="text-muted-foreground border-b font-mono text-[11px] tracking-wide uppercase">
            <th className="py-2 pr-3 pl-5 font-medium">Resource</th>
            <th className="px-3 font-medium">Kind</th>
            <th className="px-3 font-medium">Invariant</th>
            <th className="py-2 pr-5 pl-3 text-right font-medium">Conf.</th>
          </tr>
        </thead>
        <tbody>
          {invariants.map((inv) => (
            <tr
              key={`${inv.resource}-${inv.statement}`}
              className="border-b align-top last:border-b-0"
            >
              <td className="py-2.5 pr-3 pl-5 font-mono text-xs">
                {inv.resource}
              </td>
              <td className="text-muted-foreground px-3 py-2.5 font-mono text-xs whitespace-nowrap">
                {inv.kind}
                {inv.kind === "single_use" && ` ≤${inv.limit}`}
              </td>
              <td className="px-3 py-2.5 text-[13px]">
                {inv.statement}
                <span className="text-muted-foreground mt-0.5 block text-xs">
                  {inv.rationale}
                </span>
              </td>
              <td className="num text-muted-foreground py-2.5 pr-5 pl-3 text-right text-xs">
                {Math.round(inv.confidence * 100)}%
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ModelTable({ model }: { model: ApplicationModel }) {
  const resources = Object.values(model.resources).sort(
    (a, b) => b.endpoint_keys.length - a.endpoint_keys.length,
  );
  return (
    <div className="panel overflow-x-auto">
      <table className="w-full min-w-[680px] text-left">
        <thead>
          <tr className="text-muted-foreground border-b font-mono text-[11px] tracking-wide uppercase">
            <th className="py-2 pr-3 pl-5 font-medium">Resource</th>
            <th className="px-3 font-medium">Id params</th>
            <th className="px-3 text-right font-medium">Endpoints</th>
            <th className="py-2 pr-5 pl-3 font-medium">Source evidence</th>
          </tr>
        </thead>
        <tbody>
          {resources.map((r) => {
            const evidence =
              (r.ownership_evidence?.length ?? 0) +
              (r.race_evidence?.length ?? 0);
            return (
              <tr key={r.name} className="border-b align-top last:border-b-0">
                <td className="py-2.5 pr-3 pl-5 font-mono text-xs">{r.name}</td>
                <td className="text-muted-foreground px-3 py-2.5 font-mono text-xs">
                  {r.id_params.join(", ") || "–"}
                </td>
                <td className="num px-3 py-2.5 text-right text-xs">
                  {r.endpoint_keys.length}
                </td>
                <td className="py-2.5 pr-5 pl-3 text-xs">
                  {evidence === 0 ? (
                    <span className="text-muted-foreground">none found</span>
                  ) : (
                    <details>
                      <summary className="text-link cursor-pointer">
                        {r.ownership_evidence?.length ?? 0} ownership ·{" "}
                        {r.race_evidence?.length ?? 0} check-then-act
                      </summary>
                      <div className="text-muted-foreground mt-1.5 space-y-0.5 font-mono text-[11px] break-all">
                        {[
                          ...(r.ownership_evidence ?? []),
                          ...(r.race_evidence ?? []),
                        ].map((line) => (
                          <div key={line}>{line}</div>
                        ))}
                      </div>
                    </details>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
