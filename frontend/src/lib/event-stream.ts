import { config } from "@/lib/config";
import type { ExecutionEvent, Uuid } from "@/lib/types";

export type ConnectionState = "connecting" | "connected" | "disconnected";

/** Stream URL; `lastEventId` is sent as a query param when we re-create the EventSource (Req 16.5). */
export function buildStreamUrl(
  objectiveId: Uuid,
  lastEventId?: Uuid | null,
  baseUrl: string = config.apiBaseUrl,
): string {
  const q = lastEventId ? `?last_event_id=${encodeURIComponent(lastEventId)}` : "";
  return `${baseUrl}/objectives/${objectiveId}/events/stream${q}`;
}

/** Append events not seen before, preserving arrival (stored) order. Replays are dropped. */
export function mergeEvents(
  existing: readonly ExecutionEvent[],
  incoming: readonly ExecutionEvent[],
): ExecutionEvent[] {
  const seen = new Set(existing.map((e) => e.id));
  const out = [...existing];
  for (const e of incoming) {
    if (!seen.has(e.id)) {
      seen.add(e.id);
      out.push(e);
    }
  }
  return out;
}

/** Safe parse of one SSE `data:` payload; null when malformed. */
export function parseExecutionEvent(data: string): ExecutionEvent | null {
  try {
    const v = JSON.parse(data) as Partial<ExecutionEvent>;
    if (v && typeof v.id === "string" && typeof v.description === "string") {
      return v as ExecutionEvent;
    }
  } catch {
    /* fall through */
  }
  return null;
}

/**
 * Connection state after an EventSource `error`. CLOSED (2) means the browser gave up,
 * CONNECTING (0) means it is retrying; both are shown as disconnected until `open`.
 */
export function onStreamError(): ConnectionState {
  return "disconnected";
}

export const EVENT_SOURCE_CLOSED = 2;
export const SSE_EVENT_TYPE = "execution_event";
export const RECONNECT_DELAY_MS = 2000;
