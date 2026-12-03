"use client";

import { FlaskConical } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Persistent Demo_Mode indicator, rendered by the shell on every screen (Req 21.8). */
export function DemoModeIndicator() {
  const [enabled, setEnabled] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .getDemoMode()
        .then((r) => !cancelled && setEnabled(r.enabled))
        .catch(() => undefined);
    load();
    const t = setInterval(load, 10_000);
    return () => {
      cancelled = true;
      clearInterval(t);
    };
  }, []);

  if (!enabled) return null;
  return (
    <span
      role="status"
      data-testid="demo-mode-indicator"
      className="inline-flex items-center gap-1 rounded-full border border-amber-600 bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900"
    >
      <FlaskConical aria-hidden="true" className="size-3.5" />
      Demo Mode
    </span>
  );
}
