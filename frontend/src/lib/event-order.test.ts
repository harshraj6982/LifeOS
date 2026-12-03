import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { orderEvents } from "@/lib/event-order";
import type { ExecutionEvent } from "@/lib/types";

const evArb = fc.record({
  id: fc.uuid(),
  objective_id: fc.constant("o"),
  task_id: fc.constant(null),
  source: fc.constant("api"),
  description: fc.string(),
  is_fallback_data: fc.boolean(),
  occurred_at: fc
    .integer({ min: 0, max: 2_000_000_000_000 })
    .map((n) => new Date(n).toISOString()),
}) as fc.Arbitrary<ExecutionEvent>;

describe("orderEvents", () => {
  it("is chronological, a permutation of unique events, and idempotent", () => {
    fc.assert(
      fc.property(fc.array(evArb, { maxLength: 30 }), (events) => {
        const out = orderEvents(events);
        for (let i = 1; i < out.length; i++) {
          expect(Date.parse(out[i - 1].occurred_at)).toBeLessThanOrEqual(
            Date.parse(out[i].occurred_at),
          );
        }
        expect(new Set(out.map((e) => e.id))).toEqual(new Set(events.map((e) => e.id)));
        expect(out.length).toBe(new Set(events.map((e) => e.id)).size);
        expect(orderEvents(out)).toEqual(out);
      }),
    );
  });

  it("keeps arrival order for equal timestamps", () => {
    const base = { objective_id: "o", task_id: null, source: "s", is_fallback_data: false };
    const t = "2025-01-01T00:00:00Z";
    const a = { ...base, id: "a", description: "a", occurred_at: t };
    const b = { ...base, id: "b", description: "b", occurred_at: t };
    expect(orderEvents([b, a]).map((e) => e.id)).toEqual(["b", "a"]);
  });
});
