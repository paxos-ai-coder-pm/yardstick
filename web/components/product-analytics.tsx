"use client";

import { ErrorNote, Loading, Panel, Pill } from "@/components/ui-bits";
import { useApi } from "@/lib/use-api";

type Summary = { count: number; median: number | null };
type NotCollected = { status: "not_collected"; why: string };
type Metrics = {
  as_of: string;
  events_recorded: number;
  has_usage: boolean;
  north_star: { definition: string; all_time: number; last_30_days: number };
  adoption: {
    users_seen: number;
    activation_rate: number | null;
    daily_active_users: number;
    weekly_active_users: number;
    monthly_active_users: number;
    week1_retention: number | null;
    retention_eligible_users: number;
    median_hours_to_first_successful_experiment: number | null;
    experiments_per_active_user_30d: number | null;
    feature_adoption_30d: Record<string, { users: number; share: number | null }>;
  };
  business_value: {
    verified_cost_per_success_reduction_pct: Summary;
    recommendations_accepted: number;
    recommendations_validated: number;
    quality_change_points: Summary;
    failure_rate_change_points: Summary;
    p50_latency_change_pct: Summary;
    human_review_effort: NotCollected;
    customer_satisfaction: NotCollected;
  };
  event_counts: Record<string, number>;
  catalog: Record<string, string>;
};

const NONE = "No data yet";
const pct = (v: number | null) => (v == null ? NONE : `${Math.round(v * 100)}%`);
const num = (v: number | null, digits = 1) => (v == null ? NONE : v.toFixed(digits));
const med = (s: Summary, unit: string, scale = 1) =>
  s.median == null ? NONE : `${(s.median * scale).toFixed(1)}${unit} (median of ${s.count})`;

function Row({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b py-1.5 text-sm last:border-0">
      <span className="text-muted-foreground" title={note}>{label}</span>
      <span className="text-right font-mono text-xs tabular-nums">{value}</span>
    </div>
  );
}

/** The spec's product metrics, computed from events this installation recorded. */
export function ProductAnalyticsPanel() {
  const { data: m, error, loading } = useApi<Metrics>("/api/analytics/product");
  if (loading) return <Panel title="Product analytics"><Loading /></Panel>;
  if (error || !m) return <Panel title="Product analytics"><ErrorNote error={error} /></Panel>;
  const a = m.adoption;
  const b = m.business_value;
  return (
    <Panel
      title="Product analytics"
      subtitle="Usage of this installation, from recorded events. Demo data and imported history record no events. Until multi-user sign-in exists, all activity belongs to one local user."
      actions={<Pill tone={m.has_usage ? "info" : "muted"}>{m.events_recorded} events</Pill>}
    >
      <div className="grid gap-6 px-4 pb-4 lg:grid-cols-3">
        <div>
          <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">North star</h3>
          <p className="mb-2 text-xs text-muted-foreground">{m.north_star.definition}</p>
          <Row label="All time" value={m.north_star.all_time} />
          <Row label="Last 30 days" value={m.north_star.last_30_days} />
          <h3 className="mb-1 mt-4 text-xs font-medium uppercase tracking-wide text-muted-foreground">Adoption</h3>
          <Row label="Activation rate" value={pct(a.activation_rate)} note="Users with a finished live experiment that had at least one qualifying task." />
          <Row label="Daily / weekly / monthly active users" value={`${a.daily_active_users} / ${a.weekly_active_users} / ${a.monthly_active_users}`} />
          <Row label="Week-1 retention" value={a.retention_eligible_users ? pct(a.week1_retention) : "Needs 14 days of history"} />
          <Row label="Hours to first successful experiment" value={num(a.median_hours_to_first_successful_experiment)} />
          <Row label="Experiments per active user (30 days)" value={num(a.experiments_per_active_user_30d)} />
        </div>
        <div>
          <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">Feature adoption, last 30 days</h3>
          {Object.entries(a.feature_adoption_30d).map(([f, v]) => (
            <Row key={f} label={f} value={v.share == null ? NONE : `${v.users} user${v.users === 1 ? "" : "s"} · ${pct(v.share)}`} />
          ))}
        </div>
        <div>
          <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">Business value (measured on validation runs)</h3>
          <Row label="Cost per success reduction" value={med(b.verified_cost_per_success_reduction_pct, "%")} />
          <Row label="Recommendations accepted / validated" value={`${b.recommendations_accepted} / ${b.recommendations_validated}`} />
          <Row label="Quality change" value={med(b.quality_change_points, " pts", 100)} />
          <Row label="Failure rate change" value={med(b.failure_rate_change_points, " pts", 100)} />
          <Row label="P50 latency change" value={med(b.p50_latency_change_pct, "%")} />
          <Row label="Human review effort" value="Not collected" note={b.human_review_effort.why} />
          <Row label="Customer satisfaction" value="Not collected" note={b.customer_satisfaction.why} />
          <details className="mt-3 text-xs">
            <summary className="cursor-pointer text-muted-foreground">Events instrumented ({Object.keys(m.catalog).length})</summary>
            <ul className="mt-2 space-y-1">
              {Object.entries(m.catalog).map(([name, what]) => (
                <li key={name}><span className="font-mono">{name}</span> <span className="text-muted-foreground">· {m.event_counts[name] ?? 0} · {what}</span></li>
              ))}
            </ul>
          </details>
        </div>
      </div>
    </Panel>
  );
}
