"use client";

import { cn } from "@/lib/utils";

type Table = { title: string; columns: string[]; rows: (string | number)[][]; note?: string | null };
type Section = { key: string; title: string; paragraphs?: string[]; bullets?: string[]; tables?: Table[] };

/** Renders an assembled report: the same content the PDF, Excel, CSV and JSON exports use. */
export function ReportSections({ sections, dense = false }: { sections: Section[]; dense?: boolean }) {
  return (
    <div className="space-y-6">
      {sections.map((s) => (
        <section key={s.key} id={`sec-${s.key}`} className="scroll-mt-4">
          <h2 className={cn("font-heading font-semibold tracking-tight", dense ? "text-base" : "text-lg")}>{s.title}</h2>
          <div className="mt-2 space-y-2 text-sm leading-relaxed">
            {s.paragraphs?.map((p, i) => (
              <p key={i} className={cn(p.startsWith("SIMULATED") && "font-medium text-warning")}>{p}</p>
            ))}
            {s.bullets && (
              <ul className="list-disc space-y-1 pl-5">
                {s.bullets.map((b, i) => <li key={i}>{b}</li>)}
              </ul>
            )}
          </div>
          {s.tables?.map((t, i) => (
            <div key={i} className="mt-3">
              <h3 className="mb-1.5 text-xs font-medium text-muted-foreground">{t.title}</h3>
              <div className="overflow-x-auto rounded-lg border">
                <table className="w-full text-[12.5px]">
                  <thead className="bg-secondary/50 text-left text-[11.5px] text-muted-foreground">
                    <tr>{t.columns.map((c) => <th key={c} className="px-2.5 py-1.5 font-medium">{c}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y align-top">
                    {t.rows.map((r, j) => (
                      <tr key={j}>{r.map((c, k) => <td key={k} className={cn("px-2.5 py-1.5", k > 0 && typeof c !== "string" && "tabular")}>{String(c)}</td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {t.note && <p className="mt-1 text-[11px] text-muted-foreground">{t.note}</p>}
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
