import { Button } from "@/components/ui/button";
import { ResourceApiError } from "@/lib/resources";

export function ResourceError({ error, retry }: { error: Error; retry: () => void }) {
  const denied = error instanceof ResourceApiError && [401, 403].includes(error.status);
  return (
    <div role="alert">
      <p>{denied ? "Permission denied. Sign in with an account that can view these resources." : error.message}</p>
      <Button className="mt-3" variant="outline" onClick={retry}>Retry</Button>
    </div>
  );
}
