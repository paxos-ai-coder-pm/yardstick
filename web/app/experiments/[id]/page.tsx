import { Suspense } from "react";
import { Loading } from "@/components/ui-bits";
import { ExperimentDetail } from "./detail";

async function Resolved({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ExperimentDetail id={Number(id)} />;
}

export default function Page(props: PageProps<"/experiments/[id]">) {
  return (
    <Suspense fallback={<Loading label="Loading the experiment" />}>
      <Resolved params={props.params} />
    </Suspense>
  );
}
