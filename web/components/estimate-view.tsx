"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";
import type { Estimate } from "@/lib/api";
import { duration, num, usd } from "@/lib/format";
import { cn } from "@/lib/utils";

export function EstimateView({ e }: { e: Estimate }) {
  const tone = e.decision === "blocked" ? "danger" : e.decision === "confirm" ? "warning" : "success";
  return (
    <div className="space-y-3 text-sm">
      <div className={cn("flex items-center gap-2 rounded-md px-2.5 py-1.5 text-xs font-medium",
        tone === "danger" && "bg-destructive/10 text-destructive", tone === "warning" && "bg-warning/10 text-warning", tone === "success" && "bg-success/10 text-success")}>
        {tone === "success" ? <CheckCircle2 className="size-4" /> : <AlertTriangle className="size-4" />}
        {e.decision === "ok" ? "Within budget" : e.decision === "confirm" ? "Needs your confirmation" : "Blocked"}
      </div>
      {e.reasons.map((r) => <p key={r} className="text-xs text-destructive">{r}</p>)}
      <dl className="tabular grid grid-cols-2 gap-x-3 gap-y-2">
        <dt className="text-muted-foreground">Runs</dt><dd className="text-right">{num(e.runs)} ({e.tasks} tasks)</dd>
        <dt className="text-muted-foreground">Model calls</dt><dd className="text-right">{num(e.model_calls)}</dd>
        <dt className="text-muted-foreground">Tokens</dt><dd className="text-right">~{num(e.input_tokens + e.output_tokens)}</dd>
        <dt className="text-muted-foreground">Cost</dt><dd className="text-right font-medium">{usd(e.cost_usd)}</dd>
        <dt className="text-muted-foreground">Time</dt><dd className="text-right font-medium">~{duration(e.seconds)}</dd>
        <dt className="text-muted-foreground">Left this month</dt><dd className="text-right">{usd(e.caps.remaining_month_usd)}</dd>
      </dl>
      {e.judge ? (
        <p className="text-xs text-muted-foreground">Judge: <span className="text-foreground">{e.judge.model_id}</span> ({e.judge_confidence}). {e.judge_calls} judge calls included.</p>
      ) : (
        <p className="text-xs text-muted-foreground">No judge-graded tasks in this run.</p>
      )}
      <p className="text-[11px] text-muted-foreground">{e.assumptions}</p>
    </div>
  );
}
