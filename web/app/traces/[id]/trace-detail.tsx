"use client";

import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { RunView } from "@/components/run-view";
import { PageHeader } from "@/components/ui-bits";
import { useApi } from "@/lib/use-api";

export function TraceDetail({ id }: { id: number }) {
  const { data } = useApi<any>(`/api/runs/${id}`);
  return (
    <div>
      <Link href="/traces" className="mb-3 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="size-3.5" /> Execution traces</Link>
      <PageHeader title={data ? `Run ${id}: ${data.task_key} ${data.task_name}` : `Run ${id}`} description={data?.arm} />
      <RunView id={id} />
    </div>
  );
}
