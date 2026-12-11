/**
 * One appointment row in the provider queue.
 */
import { cn } from "@/lib/utils";
import { StatusBadge } from "./StatusBadge";
import { formatTime, isPast } from "../utils/format";
import { maskPhone } from "../utils/phone";
import type { AppointmentView } from "../types";

interface AppointmentCardProps {
  appointment: AppointmentView;
  showProviderName: boolean;
  busy: boolean;
  onOpen: () => void;
  onApprove: () => void;
  onDecline: () => void;
  onComplete: () => void;
}

const ACTION_BASE =
  "inline-flex h-8 items-center justify-center rounded-lg px-3 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50";

export function AppointmentCard({
  appointment,
  showProviderName,
  busy,
  onOpen,
  onApprove,
  onDecline,
  onComplete,
}: AppointmentCardProps) {
  const isPending = appointment.status === "pending";
  const canComplete = appointment.status === "confirmed" && isPast(appointment.end_time);

  return (
    <article className="rounded-xl border border-line bg-surface p-4 transition-colors hover:border-accent/40">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:gap-4">
        <button
          type="button"
          onClick={onOpen}
          aria-label={`View appointment for ${
            appointment.patient?.name ?? "unknown patient"
          }`}
          className="flex min-w-0 flex-1 items-start gap-4 text-left"
        >
          <div className="w-20 shrink-0">
            <p className="font-serif text-lg font-semibold tabular-nums leading-tight text-ink">
              {formatTime(appointment.start_time)}
            </p>
            <p className="text-xs tabular-nums text-ink-soft">
              to {formatTime(appointment.end_time)}
            </p>
          </div>

          <div className="min-w-0">
            <p className="truncate font-medium text-ink">
              {appointment.patient?.name ?? "Unknown patient"}
            </p>
            <p className="text-sm tabular-nums text-ink-soft">
              {appointment.patient?.phone
                ? maskPhone(appointment.patient.phone)
                : "Phone unavailable"}
            </p>
            <p className="mt-1 truncate text-sm text-ink-soft">
              {appointment.service?.name ?? "Unknown service"}
              {showProviderName
                ? ` · ${appointment.provider?.name ?? "Unknown doctor"}`
                : ""}
            </p>
          </div>
        </button>

        <div className="flex flex-wrap items-center gap-2 sm:justify-end">
          <StatusBadge status={appointment.status} />

          {isPending && (
            <>
              <button
                type="button"
                onClick={onApprove}
                disabled={busy}
                className={cn(ACTION_BASE, "bg-accent text-white hover:bg-accent-hover")}
              >
                Approve
              </button>
              <button
                type="button"
                onClick={onDecline}
                disabled={busy}
                className={cn(
                  ACTION_BASE,
                  "border border-line text-danger hover:bg-danger-soft"
                )}
              >
                Decline
              </button>
            </>
          )}

          {canComplete && (
            <button
              type="button"
              onClick={onComplete}
              disabled={busy}
              className={cn(
                ACTION_BASE,
                "border border-line text-accent hover:bg-accent-soft"
              )}
            >
              Mark completed
            </button>
          )}

          {busy && (
            <span className="text-xs text-ink-soft" aria-live="polite">
              Updating…
            </span>
          )}
        </div>
      </div>
    </article>
  );
}
