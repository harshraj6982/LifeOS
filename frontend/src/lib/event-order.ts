import type { ExecutionEvent } from "@/lib/types";

function time(e: ExecutionEvent): number {
  const t = Date.parse(e.occurred_at);
  return Number.isNaN(t) ? 0 : t;
}

/**
 * Chronological order by `occurred_at` (Req 16.1). Pure and stable: events with equal
 * timestamps keep their arrival order. Events repeated by id (replays after reconnect)
 * are dropped, keeping the first occurrence.
 */
export function orderEvents(events: readonly ExecutionEvent[]): ExecutionEvent[] {
  const seen = new Set<string>();
  const unique: { e: ExecutionEvent; i: number }[] = [];
  events.forEach((e, i) => {
    if (!seen.has(e.id)) {
      seen.add(e.id);
      unique.push({ e, i });
    }
  });
  return unique.sort((a, b) => time(a.e) - time(b.e) || a.i - b.i).map((x) => x.e);
}
