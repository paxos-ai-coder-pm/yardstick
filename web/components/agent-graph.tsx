"use client";

import "@xyflow/react/dist/style.css";
import { Background, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { useMemo } from "react";
import type { ArchSpec } from "@/lib/api";
import { secs, num, usd } from "@/lib/format";
import { cn } from "@/lib/utils";

export type AgentState = {
  status?: string; // waiting | planning | executing | communicating | reviewing | retrying | completed | failed
  latency_ms?: number;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number | null;
  error?: string | null;
  output_preview?: string;
};

const STATUS_STYLE: Record<string, { ring: string; dot: string; label: string }> = {
  waiting: { ring: "border-border", dot: "bg-muted-foreground/40", label: "Waiting" },
  planning: { ring: "border-info/60", dot: "bg-info animate-pulse", label: "Planning" },
  executing: { ring: "border-primary/70", dot: "bg-primary animate-pulse", label: "Executing" },
  communicating: { ring: "border-info/60", dot: "bg-info animate-pulse", label: "Communicating" },
  reviewing: { ring: "border-primary/70", dot: "bg-primary animate-pulse", label: "Reviewing" },
  retrying: { ring: "border-warning/70", dot: "bg-warning animate-pulse", label: "Retrying" },
  completed: { ring: "border-success/50", dot: "bg-success", label: "Completed" },
  failed: { ring: "border-destructive/70", dot: "bg-destructive", label: "Failed" },
  skipped: { ring: "border-dashed border-border", dot: "bg-muted-foreground/30", label: "Skipped (condition)" },
};

type AgentNodeData = { title: string; state?: AgentState; selected?: boolean; showStats: boolean };

function AgentNode({ data }: NodeProps<Node<AgentNodeData>>) {
  const st = data.state?.status ?? (data.showStats ? "waiting" : undefined);
  const s = st ? STATUS_STYLE[st] ?? STATUS_STYLE.waiting : null;
  return (
    <div
      className={cn(
        "w-[168px] rounded-lg border-[1.5px] bg-card px-3 py-2 text-left shadow-sm transition-colors",
        s?.ring ?? "border-border",
        data.selected && "ring-2 ring-primary/50",
      )}
    >
      <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-muted-foreground/50" />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[12.5px] font-medium">{data.title}</span>
        {s && <span className={cn("size-2 shrink-0 rounded-full", s.dot)} aria-hidden />}
      </div>
      {s && <div className="mt-0.5 text-[11px] text-muted-foreground">{s.label}</div>}
      {data.showStats && data.state?.latency_ms != null && (
        <div className="tabular mt-1 flex gap-2 text-[10.5px] text-muted-foreground">
          <span>{secs(data.state.latency_ms)}</span>
          <span>{num((data.state.input_tokens ?? 0) + (data.state.output_tokens ?? 0))} tok</span>
          {data.state.cost_usd ? <span>{usd(data.state.cost_usd)}</span> : null}
        </div>
      )}
      <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-muted-foreground/50" />
    </div>
  );
}

const nodeTypes = { agent: AgentNode };

export function AgentGraph({
  spec, states, onSelect, selected, height = 320, live = false, activeEdges,
}: {
  spec: ArchSpec;
  states?: Record<string, AgentState>;
  onSelect?: (role: string) => void;
  selected?: string | null;
  height?: number;
  live?: boolean;
  activeEdges?: Set<string>;
}) {
  const { nodes, edges } = useMemo(() => {
    const titles = Object.fromEntries(spec.roles.map((r) => [r.name, r.title ?? r.name]));
    const colW = 220;
    const rowH = 92;
    const maxRows = Math.max(...spec.stages.map((s) => s.length));
    const nodes: Node<AgentNodeData>[] = [];
    spec.stages.forEach((stage, si) => {
      const offset = ((maxRows - stage.length) * rowH) / 2;
      stage.forEach((name, ri) => {
        nodes.push({
          id: name,
          type: "agent",
          position: { x: si * colW, y: offset + ri * rowH },
          data: { title: titles[name] ?? name, state: states?.[name], selected: selected === name, showStats: live || !!states },
          draggable: false,
        });
      });
    });
    const edges: Edge[] = [];
    for (const r of spec.roles) {
      for (const dep of r.depends_on ?? []) {
        const id = `${dep}->${r.name}`;
        const target = states?.[r.name]?.status;
        const flowing = activeEdges?.has(id) || (live && target && !["waiting", "completed", "failed", "skipped"].includes(target));
        edges.push({
          id,
          source: dep,
          target: r.name,
          animated: !!flowing,
          style: { stroke: flowing ? "var(--primary)" : "var(--muted-foreground)", strokeOpacity: flowing ? 0.9 : 0.35, strokeWidth: flowing ? 1.6 : 1.1 },
        });
      }
    }
    return { nodes, edges };
  }, [spec, states, selected, live, activeEdges]);

  return (
    <div style={{ height }} className="rounded-lg border bg-background/40">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.15 }}
        proOptions={{ hideAttribution: true }}
        nodesConnectable={false}
        elementsSelectable={!!onSelect}
        onNodeClick={(_, n) => onSelect?.(n.id)}
        panOnScroll={false}
        zoomOnScroll={false}
        minZoom={0.4}
        maxZoom={1.4}
      >
        <Background gap={20} size={1} color="var(--border)" />
      </ReactFlow>
    </div>
  );
}
