"use client";

import Link from "next/link";
import { Info, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { SourceToggle, ThemeToggle } from "./shell";

export function PageHeader({
  title, description, actions, showSource = false,
}: { title: string; description?: string; actions?: React.ReactNode; showSource?: boolean }) {
  return (
    <header className="mb-6">
      <div className="flex flex-col gap-3 pb-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-medium leading-tight">{title}</h1>
          {description && <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{description}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {actions}
          {showSource && <SourceToggle />}
          <ThemeToggle />
        </div>
      </div>
      <div className="ruler" aria-hidden />
    </header>
  );
}

export function Panel({
  title, subtitle, children, className, actions, info, fill,
}: {
  title?: string; subtitle?: string; children: React.ReactNode; className?: string; actions?: React.ReactNode; info?: string;
  /** On screens that fit a no-scroll page, stretch to the cell: "chart" bodies fill it, "list" bodies scroll inside it. */
  fill?: "chart" | "list";
}) {
  return (
    <section className={cn("rounded-xl border bg-card", fill && "fit:flex fit:min-h-0 fit:flex-col", className)}>
      {(title || actions) && (
        <div className="flex shrink-0 items-start justify-between gap-3 px-5 pt-5">
          <div className="min-w-0">
            {title && (
              <h2 className="flex items-center gap-1.5 text-sm font-medium">
                {title}
                {info && (
                  <span title={info} className="cursor-help text-muted-foreground">
                    <Info className="size-3.5" aria-label={info} />
                  </span>
                )}
              </h2>
            )}
            {subtitle && <p className="mt-0.5 text-xs text-muted-foreground">{subtitle}</p>}
          </div>
          {actions}
        </div>
      )}
      <div className={cn(title || actions ? "px-5 pb-5 pt-4" : "p-5", fill && "fit:min-h-0 fit:flex-1", fill === "list" && "fit:overflow-y-auto")}>{children}</div>
    </section>
  );
}

export function SimulatedBadge({ className }: { className?: string }) {
  return (
    <span
      className={cn("inline-flex items-center gap-1.5 rounded border px-1.5 py-0.5 text-xs whitespace-nowrap text-muted-foreground", className)}
      title="This is synthetic demo data, not a measured result."
    >
      <span className="size-1.5 rounded-full bg-warning" aria-hidden />
      Simulated
    </span>
  );
}

export function SourceBadge({ system, className }: { system?: string | null; className?: string }) {
  if (!system) return null;
  const name = system === "lolo" ? "LoLo" : system === "9to5" ? "9to5" : system;
  return (
    <span
      className={cn("inline-flex items-center gap-1.5 rounded border px-1.5 py-0.5 text-xs whitespace-nowrap text-muted-foreground", className)}
      title={`Imported read-only from ${name}. Runs on a Claude subscription, so its cost isn't metered.`}
    >
      <span className="size-1.5 rounded-full bg-info" aria-hidden />
      Imported · {name}
    </span>
  );
}

/** A run or metric's cost: a dollar figure, "Subscription" for imported runs, or "Unpriced" when no price is set. */
export function costLabel(cost: number | null | undefined, basis?: string | null, fmt: (v: number) => string = (v) => "$" + v.toFixed(4)) {
  if (basis === "subscription") return "Subscription";
  if (cost == null) return "Unpriced";
  return fmt(cost);
}

export function Pill({ tone = "muted", children, title }: { tone?: "muted" | "success" | "warning" | "danger" | "info" | "primary"; children: React.ReactNode; title?: string }) {
  const tones = {
    muted: "bg-secondary text-muted-foreground",
    success: "bg-secondary text-success",
    warning: "bg-secondary text-warning",
    danger: "bg-secondary text-destructive",
    info: "bg-secondary text-info",
    primary: "bg-secondary text-primary",
  };
  return (
    <span title={title} className={cn("inline-flex items-center rounded px-1.5 py-0.5 text-xs whitespace-nowrap", tones[tone])}>
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, "muted" | "success" | "warning" | "danger" | "info" | "primary"> = {
  draft: "muted", queued: "info", running: "primary", paused: "warning", completed: "success",
  cancelled: "muted", failed: "danger", budget_exhausted: "warning", succeeded: "success", pending: "muted",
};

const DOT: Record<string, string> = {
  muted: "bg-muted-foreground/60", success: "bg-success", warning: "bg-warning", danger: "bg-destructive", info: "bg-info", primary: "bg-primary",
};

/** Status as a dot and plain text, so lists of runs stay quiet. */
export function StatusPill({ status }: { status: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
      <span className={cn("size-1.5 rounded-full", DOT[STATUS_TONE[status] ?? "muted"])} aria-hidden />
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground" role="status">
      <Loader2 className="size-4 animate-spin" /> {label}…
    </div>
  );
}

export function ErrorNote({ error }: { error: { message: string } | null }) {
  if (!error) return null;
  return (
    <div className="rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive" role="alert">
      {error.message}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-6 py-10 text-center">
      <p className="text-sm font-medium">{title}</p>
      {children && <div className="max-w-md text-sm text-muted-foreground">{children}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ComingInPhase({ phase, title, what, links }: { phase: number; title: string; what: string; links?: { href: string; label: string }[] }) {
  return (
    <div className="mx-auto max-w-xl py-16 text-center">
      <span className="font-mono text-xs text-muted-foreground">Coming in Phase {phase}</span>
      <h1 className="mt-4 text-2xl font-medium">{title}</h1>
      <p className="mt-2 text-sm text-muted-foreground">{what}</p>
      {links && (
        <div className="mt-6 flex flex-wrap justify-center gap-3 text-sm">
          {links.map((l) => (
            <Link key={l.href} href={l.href} className="text-primary hover:underline">{l.label}</Link>
          ))}
        </div>
      )}
    </div>
  );
}

export function Stat({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: "success" | "warning" | "danger" }) {
  return (
    <div className="min-w-0">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className={cn("tabular mt-1 font-mono text-lg font-medium", tone === "success" && "text-success", tone === "warning" && "text-warning", tone === "danger" && "text-destructive")}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-muted-foreground">{sub}</div>}
    </div>
  );
}

export const inputCls = "h-8 w-full rounded-md border border-input bg-transparent px-2.5 text-sm outline-none transition-colors focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/30 disabled:opacity-50";

export function NativeSelect(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={cn(inputCls, "pr-7 [&>option]:bg-popover", props.className)} />;
}

export function Field({ label, hint, children, htmlFor }: { label: string; hint?: string; children: React.ReactNode; htmlFor?: string }) {
  // Without an id to point at, the label wraps its control so the two stay associated.
  if (!htmlFor)
    return (
      <div className="flex flex-col gap-1">
        <label className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">{label}</span>
          {children}
        </label>
        {hint && <p className="text-xs text-muted-foreground/80">{hint}</p>}
      </div>
    );
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={htmlFor} className="text-xs font-medium text-muted-foreground">{label}</label>
      {children}
      {hint && <p className="text-xs text-muted-foreground/80">{hint}</p>}
    </div>
  );
}
