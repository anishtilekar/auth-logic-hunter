import { useQuery } from "@tanstack/react-query";
import { Moon, Sun } from "lucide-react";
import type { ReactNode } from "react";
import { Link, NavLink } from "react-router";
import { getMeta } from "@/lib/apiClient";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";

/** The turnstile ⊢ ("proves"), with a dot for the finding it proves. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden className={className}>
      <rect width="32" height="32" rx="6" className="fill-primary" />
      <path
        d="M10 8v16M10 16h12"
        className="stroke-primary-foreground"
        strokeWidth="2.6"
        strokeLinecap="round"
        fill="none"
      />
      <circle cx="23" cy="16" r="2.6" fill="var(--sev-critical)" />
    </svg>
  );
}

function NavItem({ to, children }: { to: string; children: ReactNode }) {
  return (
    <NavLink
      to={to}
      end
      className={({ isActive }) =>
        cn(
          "rounded-md px-2.5 py-1 text-[13px] transition-colors",
          isActive
            ? "bg-subtle text-foreground"
            : "text-muted-foreground hover:text-foreground",
        )
      }
    >
      {children}
    </NavLink>
  );
}

function EngineStatus() {
  const { data, isError } = useQuery({
    queryKey: ["meta"],
    queryFn: getMeta,
    refetchInterval: 30_000,
    retry: false,
  });
  const up = !!data && !isError;
  return (
    <span
      className="text-muted-foreground hidden items-center gap-1.5 font-mono text-[11px] md:flex"
      title={
        up
          ? `Backend reachable · model ${data.llm_model}`
          : "Backend unreachable"
      }
    >
      <span
        className="size-1.5 rounded-full"
        style={{ background: up ? "var(--ok)" : "var(--sev-critical)" }}
      />
      {up
        ? `llm:${data.llm_env} · cap ₹${data.budget_inr.toFixed(0)}/run`
        : "backend offline"}
    </span>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const { theme, toggle } = useTheme();
  return (
    <div className="min-h-screen">
      <header className="bg-background/90 sticky top-0 z-20 border-b backdrop-blur">
        <div className="mx-auto flex h-12 max-w-6xl items-center gap-4 px-5">
          <Link
            to="/"
            className="flex items-center gap-2"
            aria-label="Auth-Logic Hunter home"
          >
            <Mark className="size-[22px]" />
            <span className="text-[14px] font-semibold tracking-tight">
              auth-logic
              <span className="text-muted-foreground font-normal">/hunter</span>
            </span>
          </Link>
          <nav className="flex items-center gap-1">
            <NavItem to="/">Runs</NavItem>
            <NavItem to="/runs/new">New scan</NavItem>
          </nav>
          <div className="ml-auto flex items-center gap-4">
            <EngineStatus />
            <button
              type="button"
              onClick={toggle}
              className="text-muted-foreground hover:text-foreground hover:bg-subtle rounded-md p-1.5"
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            >
              {theme === "dark" ? (
                <Sun className="size-4" />
              ) : (
                <Moon className="size-4" />
              )}
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-5 pt-7 pb-16">{children}</main>
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && <div className="eyebrow mb-1.5">{eyebrow}</div>}
        <h1 className="text-[22px] leading-tight font-semibold tracking-tight">
          {title}
        </h1>
        {description && (
          <p className="text-muted-foreground mt-1 max-w-2xl text-[13.5px]">
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex shrink-0 items-center gap-2">{actions}</div>
      )}
    </div>
  );
}

export function Section({
  title,
  meta,
  children,
  className,
}: {
  title: string;
  meta?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("mt-8", className)}>
      <div className="mb-2.5 flex items-baseline justify-between gap-3">
        <h2 className="eyebrow">{title}</h2>
        {meta && <div className="text-muted-foreground text-xs">{meta}</div>}
      </div>
      {children}
    </section>
  );
}

/** Consistent placeholder for the three states every async view needs. Having one
 * component for it is what stops "loading" silently rendering as an empty page. */
export function EmptyState({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-start gap-2 rounded-lg border border-dashed px-6 py-8">
      <p className="font-medium">{title}</p>
      {hint && (
        <p className="text-muted-foreground max-w-md text-[13px]">{hint}</p>
      )}
      {action}
    </div>
  );
}

export function ErrorState({
  error,
  onRetry,
}: {
  error: Error;
  onRetry?: () => void;
}) {
  return (
    <div className="border-destructive/40 flex flex-col items-start gap-2 rounded-lg border px-4 py-3">
      <p className="text-destructive text-[13px] font-medium">
        Could not load this data
      </p>
      <p className="text-muted-foreground font-mono text-xs break-all">
        {error.message}
      </p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="text-link text-[13px] hover:underline"
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function Skeleton({ className = "" }: { className?: string }) {
  return (
    <div className={cn("bg-subtle animate-pulse rounded-md", className)} />
  );
}
