"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import {
  EVENT_SOURCE_CLOSED,
  RECONNECT_DELAY_MS,
  SSE_EVENT_TYPE,
  buildStreamUrl,
  mergeEvents,
  onStreamError,
  parseExecutionEvent,
  type ConnectionState,
} from "@/lib/event-stream";
import type { ExecutionEvent, Uuid } from "@/lib/types";

/**
 * Subscribe to an Objective's Execution_Event stream. Shows a disconnected state on any
 * error and, on reconnect, resumes from the last received event id (Req 16.5).
 */
export function useEventStream(objectiveId: Uuid | null | undefined) {
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const [state, setState] = useState<ConnectionState>("connecting");
  const lastId = useRef<Uuid | null>(null);

  useEffect(() => {
    if (!objectiveId) return;
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let disposed = false;
    lastId.current = null;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setEvents([]);

    const connect = () => {
      if (disposed) return;
      setState("connecting");
      const es = new EventSource(buildStreamUrl(objectiveId, lastId.current));
      source = es;
      es.onopen = () => setState("connected");
      es.addEventListener(SSE_EVENT_TYPE, (msg) => {
        const ev = parseExecutionEvent((msg as MessageEvent<string>).data);
        if (!ev) return;
        lastId.current = ev.id;
        setEvents((prev) => mergeEvents(prev, [ev]));
      });
      es.onerror = () => {
        setState(onStreamError());
        if (es.readyState === EVENT_SOURCE_CLOSED) {
          es.close();
          // Recover any events missed while closed, then reopen from the last id.
          timer = setTimeout(async () => {
            try {
              const missed = await api.listEvents(objectiveId, lastId.current ?? undefined);
              if (disposed) return;
              if (missed.length) {
                lastId.current = missed[missed.length - 1].id;
                setEvents((prev) => mergeEvents(prev, missed));
              }
            } catch {
              /* backend unreachable; the reconnect below will retry */
            }
            connect();
          }, RECONNECT_DELAY_MS);
        }
      };
    };
    connect();

    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      source?.close();
    };
  }, [objectiveId]);

  return { events, state, connected: state === "connected" };
}
