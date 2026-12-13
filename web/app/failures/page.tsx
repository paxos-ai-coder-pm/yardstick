import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={2}
      title="Failure analysis"
      what="Classifies failed runs, shows probable root causes kept apart from what was observed, and lets you replay a failed task with a changed configuration."
      links={[{ href: "/", label: "See failure distribution on the dashboard" }]}
    />
  );
}
