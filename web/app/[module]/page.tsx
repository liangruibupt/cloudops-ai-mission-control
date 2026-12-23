import { notFound } from "next/navigation";
import { Placeholder } from "@/components/placeholder";

const modules: Record<string, string> = {
  incidents: "Incidents",
  "ai-agent": "AI Agent",
  automation: "Automation",
  cost: "Cost",
  settings: "Settings",
};

export default async function ModulePage({ params }: { params: Promise<{ module: string }> }) {
  const { module } = await params;
  if (!Object.hasOwn(modules, module)) notFound();
  return <Placeholder title={modules[module]} />;
}
