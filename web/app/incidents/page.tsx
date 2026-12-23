import { Suspense } from "react";
import { IncidentsPage } from "@/components/incidents-page";

export default function Page() {
  return <Suspense fallback={<p role="status">Loading incidents...</p>}><IncidentsPage /></Suspense>;
}
