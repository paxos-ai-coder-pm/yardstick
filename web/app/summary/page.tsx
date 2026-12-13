import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={2}
      title="Executive summary"
      what="A one-page view of AI spend, reliability and return for leadership, generated from your experiments. It arrives with the report generator in Phase 2."
      links={[{ href: "/", label: "See the dashboard" }]}
    />
  );
}
