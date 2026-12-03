import { CircleCheck, CircleX, type LucideIcon } from "lucide-react";
import { outcomeMeta, type OutcomeIconName } from "@/lib/artifacts";
import type { VerificationRecord } from "@/lib/types";

const ICONS: Record<OutcomeIconName, LucideIcon> = {
  "circle-check": CircleCheck,
  "circle-x": CircleX,
};

/** Verification_Record outcome as icon plus text. */
export function VerificationBadge({ outcome }: { outcome: VerificationRecord["outcome"] }) {
  const meta = outcomeMeta(outcome);
  const Icon = ICONS[meta.icon];
  return (
    <span
      data-outcome={outcome}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium ${meta.className}`}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      <span>{meta.label}</span>
    </span>
  );
}
