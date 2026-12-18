export const NA = "—";

export function usd(v: number | null | undefined, digits?: number) {
  if (v === null || v === undefined || Number.isNaN(v)) return NA;
  if (v === 0) return "$0.00";
  const d = digits ?? (Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 1 ? 2 : Math.abs(v) >= 0.01 ? 3 : 4);
  return "$" + v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}

export function pct(v: number | null | undefined, digits = 1) {
  if (v === null || v === undefined || Number.isNaN(v)) return NA;
  return (v * 100).toFixed(digits) + "%";
}

export function ciPct(ci: [number, number] | null | undefined) {
  if (!ci) return null;
  return `${(ci[0] * 100).toFixed(0)}–${(ci[1] * 100).toFixed(0)}%`;
}

export function secs(ms: number | null | undefined) {
  if (ms === null || ms === undefined) return NA;
  const s = ms / 1000;
  if (s < 1) return `${Math.round(ms)} ms`;
  if (s < 90) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  return `${m}m ${Math.round(s % 60)}s`;
}

export function duration(seconds: number) {
  if (seconds < 90) return `${Math.round(seconds)} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

export function num(v: number | null | undefined) {
  if (v === null || v === undefined) return NA;
  if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(1) + "M";
  if (Math.abs(v) >= 1e4) return (v / 1e3).toFixed(1) + "k";
  return v.toLocaleString("en-US");
}

export function label(s: string | null | undefined) {
  if (!s) return NA;
  return s
    .replace(/_/g, " ")
    .replace(/^./, (c) => c.toUpperCase())
    .replace(/\b(sql|json|api|llm|csv|url|roi)\b/gi, (w) => w.toUpperCase());
}

export function date(iso: string | null | undefined) {
  if (!iso) return NA;
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

export const ARCH_NAMES: Record<string, string> = {
  single: "Single agent",
  two: "Two agents",
  four: "Four agents",
  eight: "Eight agents",
  custom: "Custom",
};
