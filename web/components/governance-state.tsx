import { Button } from "@/components/ui/button";
import { ResourceApiError } from "@/lib/resources";

export function GovernanceError({ error, retry }: { error: Error; retry?: () => void }) {
  return <div role="alert">
    <p>{error instanceof ResourceApiError && [401, 403].includes(error.status) ? "Permission denied." : error.message}</p>
    {retry && <Button variant="outline" onClick={retry}>Retry</Button>}
  </div>;
}

export function JsonValue({ value }: { value: unknown }) {
  return <pre className="overflow-x-auto whitespace-pre-wrap break-words">{JSON.stringify(value, null, 2)}</pre>;
}
