import type { RunStatus } from "@/lib/apiClient";

const STATUS_COLOR: Record<RunStatus, string> = {
  pending: "var(--sev-info)",
  running: "var(--link)",
  completed: "var(--ok)",
  failed: "var(--sev-critical)",
};

export function StatusLabel({ status }: { status: RunStatus }) {
  const live = status === "running" || status === "pending";
  return (
    <span className="inline-flex items-center gap-1.5 font-mono text-[12px]">
      <span
        className={`size-1.5 rounded-full ${live ? "animate-pulse" : ""}`}
        style={{ background: STATUS_COLOR[status] }}
      />
      {status}
    </span>
  );
}
