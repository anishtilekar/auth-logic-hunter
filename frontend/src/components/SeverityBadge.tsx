import {
  SEVERITY_COLOR,
  SEVERITY_HINT,
  SEVERITY_LABEL,
  SEVERITY_ORDER,
  isSeverity,
  type Severity,
} from "@/lib/severity";
import { cn } from "@/lib/utils";

/** Tinted label: severity is the one thing a reader scans for, and its hue is the
 * only strong colour in the UI. */
export function SeverityBadge({
  severity,
  className,
}: {
  severity: string;
  className?: string;
}) {
  const known = isSeverity(severity);
  const color = known ? SEVERITY_COLOR[severity] : "var(--sev-info)";
  return (
    <span
      title={known ? SEVERITY_HINT[severity] : undefined}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 rounded-sm px-1.5 py-px font-mono text-[10.5px] font-semibold tracking-wide uppercase",
        className,
      )}
      style={{
        color,
        background: `color-mix(in oklch, ${color} 13%, transparent)`,
        boxShadow: `inset 0 0 0 1px color-mix(in oklch, ${color} 30%, transparent)`,
      }}
    >
      {known ? SEVERITY_LABEL[severity] : severity}
    </span>
  );
}

export function SeverityDot({ severity }: { severity: Severity }) {
  return (
    <span
      className="inline-block size-2 shrink-0 rounded-[2px]"
      style={{ background: SEVERITY_COLOR[severity] }}
    />
  );
}

/** One stacked bar for a set of severity counts. Thin in tables, taller as a summary. */
export function SeverityBar({
  counts,
  className,
}: {
  counts: Record<string, number>;
  className?: string;
}) {
  const total = SEVERITY_ORDER.reduce((sum, s) => sum + (counts[s] ?? 0), 0);
  if (total === 0)
    return <div className={cn("bg-subtle rounded-[2px]", className)} />;
  return (
    <div className={cn("flex gap-px overflow-hidden rounded-[2px]", className)}>
      {SEVERITY_ORDER.filter((s) => (counts[s] ?? 0) > 0).map((s) => (
        <div
          key={s}
          title={`${counts[s]} ${SEVERITY_LABEL[s].toLowerCase()}`}
          style={{ flexGrow: counts[s], background: SEVERITY_COLOR[s] }}
        />
      ))}
    </div>
  );
}
