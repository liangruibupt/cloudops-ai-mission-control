import Link from "next/link";

const navigation = [
  ["Dashboard", "/"],
  ["Resources", "/resources"],
  ["Incidents", "/incidents"],
  ["AI Agent", "/ai-agent"],
  ["Automation", "/automation"],
  ["Cost", "/cost"],
  ["Settings", "/settings"],
] as const;

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen md:flex">
      <aside className="bg-slate-900 p-5 text-white md:min-h-screen md:w-56">
        <div className="mb-6 font-bold">CloudOps</div>
        <nav aria-label="Main navigation" className="flex flex-wrap gap-2 md:flex-col">
          {navigation.map(([label, href]) => (
            <Link key={href} href={href} className="rounded px-3 py-2 text-sm hover:bg-slate-700">
              {label}
            </Link>
          ))}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="border-b border-slate-200 bg-white px-6 py-4 font-semibold">
          CloudOps AI Mission Control
        </header>
        <main className="mx-auto max-w-7xl p-6">{children}</main>
      </div>
    </div>
  );
}
