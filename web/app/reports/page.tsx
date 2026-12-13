import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={2}
      title="Reports"
      what="Executive reports with methodology, statistics, cost and failure analysis, exported as PDF, CSV, JSON or Excel. Experiment data already exports as CSV and JSON from each experiment."
      links={[{ href: "/experiments", label: "Go to experiments" }]}
    />
  );
}
