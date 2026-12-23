export function Placeholder({ title }: { title: string }) {
  return (
    <section>
      <h1 className="text-2xl font-bold">{title}</h1>
      <p className="mt-4 text-slate-600">This page is coming soon.</p>
    </section>
  );
}
