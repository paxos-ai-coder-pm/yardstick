import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={2}
      title="Execution traces"
      what="A searchable timeline of every agent step across experiments, with replay. Until then, open any run from an experiment to see its full trace."
      links={[{ href: "/experiments", label: "Go to experiments" }]}
    />
  );
}
