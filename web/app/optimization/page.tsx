import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={3}
      title="Optimization engine"
      what="Recommends cheaper or better configurations from experiment evidence, with sample sizes, uncertainty and a validation experiment for each."
      links={[{ href: "/experiments", label: "Run experiments to build evidence" }]}
    />
  );
}
