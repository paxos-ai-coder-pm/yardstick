import { Suspense } from "react";
import { Loading } from "@/components/ui-bits";
import { TraceDetail } from "./trace-detail";

async function Resolved({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <TraceDetail id={Number(id)} />;
}

export default function Page(props: PageProps<"/traces/[id]">) {
  return (
    <Suspense fallback={<Loading label="Loading the run" />}>
      <Resolved params={props.params} />
    </Suspense>
  );
}
