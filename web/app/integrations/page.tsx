import { ComingInPhase } from "@/components/ui-bits";

export default function Page() {
  return (
    <ComingInPhase
      phase={3}
      title="Integrations"
      what="Read-only importers that bring runs from 9to5 and LoLo into Yardstick's dashboards, labeled by source."
      links={[{ href: "/settings", label: "Provider settings" }]}
    />
  );
}
