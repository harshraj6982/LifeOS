export function PlaceholderPage({ title, note }: { title: string; note?: string }) {
  return (
    <section>
      <h1 className="text-2xl font-semibold">{title}</h1>
      {note ? <p className="mt-2 text-sm text-muted-foreground">{note}</p> : null}
    </section>
  );
}
