"use client";

import "@xyflow/react/dist/style.css";
import {
  addEdge, Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useEdgesState, useNodesState, useReactFlow,
  type Connection, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { CircleCheck, GripVertical, Plus, Save, Trash2, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, inputCls, NativeSelect, Pill } from "@/components/ui-bits";
import { ApiError, post } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const FINAL_RULE = "End your reply with a line that starts with 'FINAL ANSWER:' followed by the answer in exactly the format the task asks for.";

type Role = {
  name: string; title: string; system: string; depends_on: string[]; model?: string | null;
  max_tokens?: number | null; max_retries?: number | null; budget_usd?: number | null;
  condition?: { type: "always" | "if_contains" | "if_not_contains"; role?: string; text?: string } | null;
};
type Spec = { roles: Role[]; stages?: string[][]; final_role: string; layout?: Record<string, { x: number; y: number }> };

const TEMPLATES: { key: string; title: string; system: string }[] = [
  { key: "planner", title: "Planner", system: "You break the task into clear steps and list what a correct answer must contain. Don't solve it. Be concise: no more than 150 words." },
  { key: "executor", title: "Executor", system: "You solve the task, following any plan you are given. Be concise: no more than 150 words unless the task needs code." },
  { key: "checker", title: "Checker", system: "You check the previous answer for mistakes and missing requirements. Start your reply with PASS if it is correct, or FAIL followed by what is wrong." },
  { key: "reviewer", title: "Reviewer", system: "You read the work so far and write the best final answer, fixing any problems the checks found." },
  { key: "agent", title: "Agent", system: "Describe this agent's responsibility." },
];

type NodeData = { role: Role; isFinal: boolean; selected: boolean };

function EditorNode({ data }: NodeProps<Node<NodeData>>) {
  const r = data.role;
  return (
    <div className={cn("w-[180px] rounded-lg border-[1.5px] bg-card px-3 py-2 text-left shadow-sm", data.selected ? "border-primary ring-2 ring-primary/30" : "border-border")}>
      <Handle type="target" position={Position.Left} className="!size-2.5 !border-2 !border-background !bg-muted-foreground" />
      <div className="flex items-center justify-between gap-1">
        <span className="truncate text-[12.5px] font-medium">{r.title || r.name}</span>
        {data.isFinal && <span className="rounded bg-primary/15 px-1 text-[10px] text-primary">final</span>}
      </div>
      <div className="mt-0.5 truncate font-mono text-[10.5px] text-muted-foreground">{r.name}</div>
      <div className="mt-1 flex flex-wrap gap-1 text-[10px] text-muted-foreground">
        {r.model && <span className="rounded bg-secondary px-1">{r.model}</span>}
        {r.condition && r.condition.type !== "always" && <span className="rounded bg-warning/15 px-1 text-warning">conditional</span>}
        {r.budget_usd != null && <span className="rounded bg-secondary px-1">${r.budget_usd}</span>}
        {r.max_retries != null && <span className="rounded bg-secondary px-1">{r.max_retries} retries</span>}
      </div>
      <Handle type="source" position={Position.Right} className="!size-2.5 !border-2 !border-background !bg-primary" />
    </div>
  );
}
const nodeTypes = { agent: EditorNode };

function uniqueName(base: string, taken: Set<string>) {
  let n = base, i = 2;
  while (taken.has(n)) n = `${base}_${i++}`;
  return n;
}

function initialLayout(spec: Spec) {
  if (spec.layout) return spec.layout;
  const out: Record<string, { x: number; y: number }> = {};
  (spec.stages ?? [spec.roles.map((r) => r.name)]).forEach((stage, si) =>
    stage.forEach((n, ri) => { out[n] = { x: si * 230, y: ri * 110 }; }));
  return out;
}

export function WorkflowEditor(props: { initial: Spec; initialName: string; onSaved: (cfg: any) => void; onCancel: () => void }) {
  return <ReactFlowProvider><Editor {...props} /></ReactFlowProvider>;
}

function Editor({ initial, initialName, onSaved, onCancel }: { initial: Spec; initialName: string; onSaved: (cfg: any) => void; onCancel: () => void }) {
  const [roles, setRoles] = useState<Role[]>(initial.roles.map((r) => ({ ...r, depends_on: [...(r.depends_on ?? [])] })));
  const [finalRole, setFinalRole] = useState(initial.final_role);
  const [name, setName] = useState(initialName);
  const [sel, setSel] = useState<string | null>(initial.final_role ?? null);
  const layout = useRef(initialLayout(initial));
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<NodeData>>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [check, setCheck] = useState<{ valid: boolean; problems: string[]; stages: string[][] } | null>(null);
  const [saving, setSaving] = useState(false);
  const flow = useReactFlow();
  const models = useApi<any[]>("/api/models").data;

  // Roles are the source of truth; nodes and edges are drawn from them.
  useEffect(() => {
    setNodes((prev) => roles.map((r) => {
      const p = prev.find((n) => n.id === r.name);
      return { id: r.name, type: "agent", position: p?.position ?? layout.current[r.name] ?? { x: 40, y: 40 }, data: { role: r, isFinal: r.name === finalRole, selected: r.name === sel } };
    }));
    setEdges(roles.flatMap((r) => r.depends_on.map((d) => ({
      id: `${d}->${r.name}`, source: d, target: r.name, markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 },
      style: { strokeWidth: 1.4 }, label: r.condition && r.condition.type !== "always" && r.condition.role === d ? "if" : undefined,
    }))));
  }, [roles, finalRole, sel, setNodes, setEdges]);

  const spec: Spec = useMemo(() => ({
    roles: roles.map((r) => ({ ...r, model: r.model || null })),
    final_role: finalRole,
    layout: Object.fromEntries(nodes.map((n) => [n.id, { x: Math.round(n.position.x), y: Math.round(n.position.y) }])),
  }), [roles, finalRole, nodes]);

  useEffect(() => {
    const t = setTimeout(() => {
      post<any>("/api/agent-configs/validate", { name: name || "draft", spec: { roles: spec.roles, final_role: spec.final_role } })
        .then(setCheck).catch(() => setCheck(null));
    }, 350);
    return () => clearTimeout(t);
  }, [spec.roles, spec.final_role, name]);

  const update = (n: string, patch: Partial<Role>) => setRoles((rs) => rs.map((r) => (r.name === n ? { ...r, ...patch } : r)));

  function addRole(tplKey: string, position?: { x: number; y: number }) {
    const tpl = TEMPLATES.find((t) => t.key === tplKey) ?? TEMPLATES[TEMPLATES.length - 1];
    const taken = new Set(roles.map((r) => r.name));
    const n = uniqueName(tpl.key, taken);
    layout.current[n] = position ?? { x: 60 + (roles.length % 4) * 60, y: 60 + roles.length * 30 };
    setRoles((rs) => [...rs, { name: n, title: tpl.title + (n !== tpl.key ? ` ${n.split("_").pop()}` : ""), system: tpl.system, depends_on: [] }]);
    if (!finalRole) setFinalRole(n);
    setSel(n);
  }

  function removeRole(n: string) {
    setRoles((rs) => rs.filter((r) => r.name !== n).map((r) => ({
      ...r, depends_on: r.depends_on.filter((d) => d !== n), condition: r.condition?.role === n ? null : r.condition,
    })));
    if (finalRole === n) setFinalRole(roles.find((r) => r.name !== n)?.name ?? "");
    setSel(null);
  }

  function rename(old: string, next: string) {
    const clean = next.toLowerCase().replace(/[^a-z0-9_]/g, "_").slice(0, 40);
    if (!clean || clean === old || roles.some((r) => r.name === clean)) return;
    setNodes((ns) => ns.map((nd) => (nd.id === old ? { ...nd, id: clean } : nd)));
    layout.current[clean] = layout.current[old] ?? nodes.find((nd) => nd.id === old)?.position ?? { x: 40, y: 40 };
    setRoles((rs) => rs.map((r) => ({
      ...r, name: r.name === old ? clean : r.name, depends_on: r.depends_on.map((d) => (d === old ? clean : d)),
      condition: r.condition?.role === old ? { ...r.condition, role: clean } : r.condition,
    })));
    if (finalRole === old) setFinalRole(clean);
    setSel(clean);
  }

  const onConnect = useCallback((c: Connection) => {
    if (!c.source || !c.target || c.source === c.target) return;
    setRoles((rs) => rs.map((r) => (r.name === c.target && !r.depends_on.includes(c.source!) ? { ...r, depends_on: [...r.depends_on, c.source!] } : r)));
    setEdges((es) => addEdge(c, es));
  }, [setEdges]);

  const onEdgesDelete = useCallback((del: Edge[]) => {
    setRoles((rs) => rs.map((r) => {
      const gone = del.filter((e) => e.target === r.name).map((e) => e.source);
      if (!gone.length) return r;
      return { ...r, depends_on: r.depends_on.filter((d) => !gone.includes(d)), condition: r.condition && gone.includes(r.condition.role ?? "") ? null : r.condition };
    }));
  }, []);

  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    const key = e.dataTransfer.getData("application/yardstick-agent");
    if (!key) return;
    addRole(key, flow.screenToFlowPosition({ x: e.clientX, y: e.clientY }));
  }

  async function save() {
    setSaving(true);
    try {
      const cfg = await post<any>("/api/agent-configs", { name: name.trim(), spec });
      toast.success(`Saved ${cfg.name} v${cfg.version}. It's now available in the experiment builder.`);
      onSaved(cfg);
    } catch (e) {
      const d = (e as ApiError).detail as any;
      toast.error(d?.errors ? d.errors.join(" ") : (e as ApiError).message);
    } finally {
      setSaving(false);
    }
  }

  const r = roles.find((x) => x.name === sel);
  const finalPrompt = roles.find((x) => x.name === finalRole)?.system ?? "";
  const llms = (models ?? []).filter((m) => m.kind === "llm" && m.provider_key !== "demo-hosted");

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-3">
        <div className="flex flex-wrap items-end gap-3 rounded-xl border bg-card p-3">
          <Field label="Workflow name"><input className={cn(inputCls, "w-64")} value={name} onChange={(e) => setName(e.target.value)} maxLength={200} /></Field>
          <Field label="Final agent (writes the graded answer)">
            <NativeSelect className="w-52" value={finalRole} onChange={(e) => setFinalRole(e.target.value)}>
              {roles.map((x) => <option key={x.name} value={x.name}>{x.title || x.name}</option>)}
            </NativeSelect>
          </Field>
          <div className="ml-auto flex gap-2">
            <Button variant="outline" size="sm" onClick={onCancel}>Cancel</Button>
            <Button size="sm" onClick={save} disabled={saving || !check?.valid || !name.trim()}><Save /> {saving ? "Saving…" : "Save version"}</Button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted-foreground">Drag onto the canvas:</span>
          {TEMPLATES.map((t) => (
            <button key={t.key} draggable onDragStart={(e) => { e.dataTransfer.setData("application/yardstick-agent", t.key); e.dataTransfer.effectAllowed = "move"; }}
              onClick={() => addRole(t.key)} title="Drag onto the canvas, or click to add"
              className="inline-flex cursor-grab items-center gap-1 rounded-md border bg-card px-2 py-1 hover:bg-secondary active:cursor-grabbing">
              <GripVertical className="size-3 text-muted-foreground" /> {t.title}
            </button>
          ))}
        </div>
        <div className="h-[460px] rounded-xl border bg-background/40" onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }} onDrop={onDrop}>
          <ReactFlow
            nodes={nodes} edges={edges} nodeTypes={nodeTypes}
            onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect} onEdgesDelete={onEdgesDelete}
            onNodeClick={(_, n) => setSel(n.id)} onPaneClick={() => setSel(null)}
            onNodesDelete={(ns) => ns.forEach((n) => removeRole(n.id))}
            fitView fitViewOptions={{ padding: 0.2 }} proOptions={{ hideAttribution: true }} deleteKeyCode={["Delete", "Backspace"]}
          >
            <Background gap={20} size={1} color="var(--border)" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        <p className="text-xs text-muted-foreground">Connect an agent&apos;s right handle to another agent&apos;s left handle to pass its output along. Agents whose inputs are ready run together in parallel; a chain runs in sequence. Select a connection and press Delete to remove it.</p>
        <div className="rounded-xl border bg-card p-3 text-sm">
          {!check ? <span className="text-muted-foreground">Checking…</span> : (
            <>
              <div className="mb-1 flex items-center gap-1.5 font-medium">
                {check.valid ? <><CircleCheck className="size-4 text-success" /> Valid workflow</> : <><TriangleAlert className="size-4 text-warning" /> {check.problems.length} problem{check.problems.length !== 1 && "s"}</>}
              </div>
              {check.valid ? (
                <ol className="space-y-0.5 text-xs text-muted-foreground">
                  {check.stages.map((s, i) => <li key={i}>Stage {i + 1}: {s.map((n) => roles.find((x) => x.name === n)?.title || n).join(" + ")}{s.length > 1 && " (in parallel)"}</li>)}
                </ol>
              ) : <ul className="list-disc space-y-0.5 pl-5 text-xs text-warning">{check.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
              {finalPrompt && !/final answer/i.test(finalPrompt) && (
                <p className="mt-2 text-xs text-warning">The final agent&apos;s prompt doesn&apos;t ask for a &quot;FINAL ANSWER:&quot; line, which most graders read. <button className="text-primary hover:underline" onClick={() => update(finalRole, { system: `${finalPrompt.trim()} ${FINAL_RULE}` })}>Add it</button></p>
              )}
            </>
          )}
        </div>
      </div>

      <div className="rounded-xl border bg-card p-4">
        {!r ? (
          <div className="text-sm text-muted-foreground">
            <p>Select an agent to edit its responsibility, model, budget, retries and condition.</p>
            <Button size="sm" variant="outline" className="mt-3" onClick={() => addRole("agent")}><Plus /> Add an agent</Button>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium">Agent</h3>
              <Button size="xs" variant="ghost" onClick={() => removeRole(r.name)} disabled={roles.length <= 1}><Trash2 /> Remove</Button>
            </div>
            <Field label="Title"><input className={inputCls} value={r.title} onChange={(e) => update(r.name, { title: e.target.value })} maxLength={80} /></Field>
            <Field label="ID" hint="Lowercase letters, digits and _. Used in traces.">
              <input key={r.name} className={cn(inputCls, "font-mono")} defaultValue={r.name} onBlur={(e) => rename(r.name, e.target.value)} />
            </Field>
            <Field label="Responsibility (system prompt)">
              <textarea className={cn(inputCls, "h-36 py-1.5 font-mono text-[12px]")} value={r.system} onChange={(e) => update(r.name, { system: e.target.value })} />
            </Field>
            <Field label="Model" hint="Blank uses the experiment's model. Must be on the same provider.">
              <NativeSelect value={r.model ?? ""} onChange={(e) => update(r.name, { model: e.target.value || null })}>
                <option value="">Experiment&apos;s model</option>
                {llms.map((m) => <option key={`${m.provider_key}:${m.model_id}`} value={m.model_id}>{m.provider} · {m.model_id}</option>)}
              </NativeSelect>
            </Field>
            <div className="grid grid-cols-3 gap-2">
              <Field label="Max tokens"><input type="number" min={16} max={8192} className={inputCls} value={r.max_tokens ?? ""} placeholder="default" onChange={(e) => update(r.name, { max_tokens: e.target.value ? +e.target.value : null })} /></Field>
              <Field label="Retries"><input type="number" min={0} max={5} className={inputCls} value={r.max_retries ?? ""} placeholder="default" onChange={(e) => update(r.name, { max_retries: e.target.value === "" ? null : +e.target.value })} /></Field>
              <Field label="Budget $"><input type="number" min={0} step={0.001} className={inputCls} value={r.budget_usd ?? ""} placeholder="none" onChange={(e) => update(r.name, { budget_usd: e.target.value ? +e.target.value : null })} /></Field>
            </div>
            <div>
              <div className="mb-1 text-xs font-medium text-muted-foreground">Reads output from</div>
              <div className="flex flex-wrap gap-1">{r.depends_on.length ? r.depends_on.map((d) => <Pill key={d}>{roles.find((x) => x.name === d)?.title || d}</Pill>) : <span className="text-xs text-muted-foreground">Only the task. Connect agents on the canvas.</span>}</div>
            </div>
            <Field label="Run this agent">
              <NativeSelect value={r.condition?.type ?? "always"} onChange={(e) => update(r.name, { condition: e.target.value === "always" ? null : { type: e.target.value as any, role: r.condition?.role ?? r.depends_on[0], text: r.condition?.text ?? "FAIL" } })} disabled={!r.depends_on.length || r.name === finalRole}>
                <option value="always">Always</option>
                <option value="if_contains">Only if an input contains…</option>
                <option value="if_not_contains">Only if an input doesn&apos;t contain…</option>
              </NativeSelect>
            </Field>
            {r.condition && r.condition.type !== "always" && (
              <div className="grid grid-cols-2 gap-2">
                <Field label="Input">
                  <NativeSelect value={r.condition.role ?? ""} onChange={(e) => update(r.name, { condition: { ...r.condition!, role: e.target.value } })}>
                    {r.depends_on.map((d) => <option key={d} value={d}>{roles.find((x) => x.name === d)?.title || d}</option>)}
                  </NativeSelect>
                </Field>
                <Field label="Text"><input className={inputCls} value={r.condition.text ?? ""} onChange={(e) => update(r.name, { condition: { ...r.condition!, text: e.target.value } })} /></Field>
              </div>
            )}
            {r.name === finalRole && <p className="text-[11px] text-muted-foreground">The final agent always runs, because every run needs a graded answer.</p>}
          </div>
        )}
      </div>
    </div>
  );
}
