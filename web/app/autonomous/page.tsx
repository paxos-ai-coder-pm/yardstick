import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={3}
      title="Autonomous experiments"
      what="A loop that proposes a change, tests it against the baseline, keeps it only if the confidence interval clears the target, and validates the winner on holdout tasks."
      links={[{ href: "/experiments", label: "Go to experiments" }]}
    />
  );
}
