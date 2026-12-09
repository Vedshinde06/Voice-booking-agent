/**
 * Status pill shared by appointment cards and the detail drawer.
 */
import { cn } from "@/lib/utils";
import type { AppointmentStatus } from "../types";

const STYLES: Record<AppointmentStatus, string> = {
  pending: "border-pending/40 bg-pending-soft text-pending",
  confirmed: "border-accent/30 bg-accent-soft text-accent",
  completed: "border-line bg-muted text-ink-soft",
  cancelled: "border-danger/30 bg-danger-soft text-danger",
};

const LABELS: Record<AppointmentStatus, string> = {
  pending: "Pending approval",
  confirmed: "Confirmed",
  completed: "Completed",
  cancelled: "Cancelled",
};

export function StatusBadge({ status }: { status: AppointmentStatus }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium",
        STYLES[status]
      )}
    >
      {LABELS[status]}
    </span>
  );
}
