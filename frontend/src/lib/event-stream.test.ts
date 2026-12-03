import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { buildStreamUrl, mergeEvents, parseExecutionEvent } from "@/lib/event-stream";
import type { ExecutionEvent } from "@/lib/types";

const ev = (id: string): ExecutionEvent => ({
  id,
  objective_id: "o",
  task_id: null,
  source: "api",
  description: id,
  is_fallback_data: false,
  occurred_at: "2025-01-01T00:00:00Z",
});

describe("event stream helpers", () => {
  it("adds last_event_id only when resuming", () => {
    expect(buildStreamUrl("o1", null, "http://x")).toBe("http://x/objectives/o1/events/stream");
    expect(buildStreamUrl("o1", "e9", "http://x")).toBe(
      "http://x/objectives/o1/events/stream?last_event_id=e9",
    );
  });

  it("mergeEvents drops replays and keeps order", () => {
    fc.assert(
      fc.property(fc.uniqueArray(fc.uuid(), { maxLength: 20 }), fc.nat(20), (ids, cut) => {
        const all = ids.map(ev);
        const first = all.slice(0, cut);
        // reconnect replays an overlapping prefix
        const merged = mergeEvents(first, all);
        expect(merged.map((e) => e.id)).toEqual(ids);
        expect(mergeEvents(merged, all)).toEqual(merged);
      }),
    );
  });

  it("parses valid payloads and rejects malformed ones", () => {
    expect(parseExecutionEvent(JSON.stringify(ev("a")))?.id).toBe("a");
    expect(parseExecutionEvent("not json")).toBeNull();
    expect(parseExecutionEvent("{}")).toBeNull();
  });
});
