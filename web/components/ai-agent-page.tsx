import { InvestigationPanel } from "@/components/investigation-panel";

export function AiAgentPage() {
  return <section className="space-y-4">
    <h1 className="text-2xl font-bold">AI Agent</h1>
    <p>Investigate cloud incidents using read-only evidence. Results and hypotheses should be reviewed before taking action.</p>
    <InvestigationPanel />
  </section>;
}
