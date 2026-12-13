"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity, BarChart3, Bot, Boxes, Calculator, ChevronsLeft, ChevronsRight, CircleDollarSign, FileText,
  FlaskConical, Gauge, LayoutDashboard, ListChecks, Moon, Plug, Repeat, ScrollText, Settings, Sparkles, Sun,
  TriangleAlert, Wand2,
} from "lucide-react";
import { useAppState } from "./app-state";
import { cn } from "@/lib/utils";

type Item = { href: string; label: string; icon: React.ElementType; phase?: number };
const NAV: { section: string; items: Item[] }[] = [
  { section: "Overview", items: [
    { href: "/", label: "Dashboard", icon: LayoutDashboard },
    { href: "/summary", label: "Executive Summary", icon: FileText, phase: 2 },
  ] },
  { section: "Workspace", items: [
    { href: "/playground", label: "Model Playground", icon: Sparkles },
    { href: "/experiments", label: "Experiment Builder", icon: FlaskConical },
    { href: "/agents", label: "Agent Studio", icon: Bot },
    { href: "/benchmarks", label: "Benchmarks", icon: ListChecks },
  ] },
  { section: "Monitoring", items: [
    { href: "/live", label: "Live Executions", icon: Activity },
    { href: "/evaluations", label: "Evaluations", icon: Gauge },
    { href: "/traces", label: "Execution Traces", icon: ScrollText, phase: 2 },
    { href: "/failures", label: "Failure Analysis", icon: TriangleAlert, phase: 2 },
  ] },
  { section: "Intelligence", items: [
    { href: "/costs", label: "Cost Analytics", icon: CircleDollarSign },
    { href: "/roi", label: "ROI Calculator", icon: Calculator, phase: 2 },
    { href: "/optimization", label: "Optimization Engine", icon: Wand2, phase: 3 },
    { href: "/autonomous", label: "Autonomous Experiments", icon: Repeat, phase: 3 },
  ] },
  { section: "Management", items: [
    { href: "/reports", label: "Reports", icon: BarChart3, phase: 2 },
    { href: "/integrations", label: "Integrations", icon: Plug, phase: 3 },
    { href: "/settings", label: "Settings", icon: Settings },
  ] },
];

export function Sidebar() {
  const pathname = usePathname();
  const { collapsed, setCollapsed } = useAppState();
  return (
    <aside
      className={cn(
        "sticky top-0 hidden h-screen shrink-0 flex-col border-r border-sidebar-border bg-sidebar md:flex",
        "transition-[width] duration-200",
        collapsed ? "w-[60px]" : "w-[232px]",
      )}
    >
      <div className="flex h-14 items-center gap-2 px-4">
        <Boxes className="size-5 shrink-0 text-primary" aria-hidden />
        {!collapsed && <span className="font-heading text-[15px] font-semibold tracking-tight">Yardstick</span>}
      </div>
      <nav className="flex-1 overflow-y-auto px-2 pb-4" aria-label="Main">
        {NAV.map((g) => (
          <div key={g.section} className="mt-4 first:mt-1">
            {!collapsed && (
              <div className="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground/70">
                {g.section}
              </div>
            )}
            {g.items.map((it) => {
              const active = it.href === "/" ? pathname === "/" : pathname.startsWith(it.href);
              const Icon = it.icon;
              return (
                <Link
                  key={it.href}
                  href={it.href}
                  title={collapsed ? it.label : undefined}
                  className={cn(
                    "group flex h-8 items-center gap-2.5 rounded-md px-2 text-[13px] transition-colors",
                    active
                      ? "bg-sidebar-accent text-foreground"
                      : "text-muted-foreground hover:bg-sidebar-accent/60 hover:text-foreground",
                  )}
                >
                  <Icon className={cn("size-4 shrink-0", active && "text-primary")} aria-hidden />
                  {!collapsed && <span className="truncate">{it.label}</span>}
                  {!collapsed && it.phase && (
                    <span className="ml-auto rounded px-1 text-[10px] text-muted-foreground/60">P{it.phase}</span>
                  )}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>
      <button
        onClick={() => setCollapsed(!collapsed)}
        className="flex h-10 items-center gap-2 border-t border-sidebar-border px-4 text-xs text-muted-foreground hover:text-foreground"
        aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
      >
        {collapsed ? <ChevronsRight className="size-4" /> : <><ChevronsLeft className="size-4" /> Collapse</>}
      </button>
    </aside>
  );
}

export function MobileNav() {
  const pathname = usePathname();
  const items = NAV.flatMap((g) => g.items).filter((i) => !i.phase);
  return (
    <nav className="flex gap-1 overflow-x-auto border-b px-3 py-2 md:hidden" aria-label="Main">
      {items.map((it) => (
        <Link
          key={it.href}
          href={it.href}
          className={cn(
            "whitespace-nowrap rounded-md px-2.5 py-1 text-xs",
            (it.href === "/" ? pathname === "/" : pathname.startsWith(it.href))
              ? "bg-secondary text-foreground"
              : "text-muted-foreground",
          )}
        >
          {it.label}
        </Link>
      ))}
    </nav>
  );
}

export function SourceToggle() {
  const { source, setSource } = useAppState();
  return (
    <div className="inline-flex rounded-lg border bg-card p-0.5 text-xs" role="radiogroup" aria-label="Data source">
      {(["demo", "live"] as const).map((s) => (
        <button
          key={s}
          role="radio"
          aria-checked={source === s}
          onClick={() => setSource(s)}
          className={cn(
            "rounded-md px-2.5 py-1 transition-colors",
            source === s ? "bg-secondary text-foreground" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {s === "demo" ? "Demo data" : "Live data"}
        </button>
      ))}
    </div>
  );
}

export function ThemeToggle() {
  const { theme, toggleTheme } = useAppState();
  return (
    <button
      onClick={toggleTheme}
      className="inline-flex size-8 items-center justify-center rounded-md border bg-card text-muted-foreground hover:text-foreground"
      aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
    >
      {theme === "dark" ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}
