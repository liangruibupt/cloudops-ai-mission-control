import { ResourcesPage } from "@/components/resources-page";
import { Suspense } from "react";

export default function Page() {
  return <Suspense fallback={<p role="status">Loading resources...</p>}><ResourcesPage /></Suspense>;
}
