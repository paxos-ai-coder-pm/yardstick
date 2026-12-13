import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={2}
      title="ROI calculator"
      what="An interactive model of monthly and annual cost, savings, break-even volume, payback period and total cost of ownership, with every assumption shown."
      links={[{ href: "/costs", label: "See measured costs" }]}
    />
  );
}
