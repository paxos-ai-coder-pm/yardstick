import { Suspense } from "react";
import { Loading } from "@/components/ui-bits";
import { AutonomousDetail } from "./detail";

async function Resolved({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AutonomousDetail id={Number(id)} />;
}

export default function Page(props: PageProps<"/autonomous/[id]">) {
  return (
    <Suspense fallback={<Loading label="Loading the autonomous run" />}>
      <Resolved params={props.params} />
    </Suspense>
  );
}
