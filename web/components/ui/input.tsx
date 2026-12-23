import { cn } from "@/lib/utils";

export function Input({ className, ...props }: React.ComponentProps<"input">) {
  return <input className={cn("h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm", className)} {...props} />;
}
