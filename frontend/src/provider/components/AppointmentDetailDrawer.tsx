/**
 * Right-hand drawer with the full appointment record and actions.
 */
import { useEffect, useRef, type ReactNode } from "react";
import { StatusBadge } from "./StatusBadge";
import {
  formatDateLong,
  formatDateTime,
  formatPrice,
  formatTimeRange,
  isPast,
} from "../utils/format";
import type { AppointmentView } from "../types";

interface AppointmentDetailDrawerProps {
  appointment: AppointmentView | null;
  busy: boolean;
  actionError: string | null;
  onClose: () => void;
  onApprove: (appointmentId: number) => void;
  onDecline: (appointmentId: number) => void;
  onComplete: (appointmentId: number) => void;
}

function DetailRow({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="flex justify-between gap-6 py-2.5">
      <dt className="shrink-0 text-sm text-ink-soft">{label}</dt>
      <dd className="min-w-0 break-words text-right text-sm text-ink">
        {children}
      </dd>
    </div>
  );
}

function SectionHeading({ children }: { children: ReactNode }) {
  return (
    <h3 className="text-xs font-medium uppercase tracking-wide text-ink-soft">
      {children}
    </h3>
  );
}

export function AppointmentDetailDrawer({
  appointment,
  busy,
  actionError,
  onClose,
  onApprove,
  onDecline,
  onComplete,
}: AppointmentDetailDrawerProps) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const isOpen = appointment !== null;

  useEffect(() => {
    if (!isOpen) return;

    const previouslyFocused = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;

    closeRef.current?.focus();
    document.body.style.overflow = "hidden";

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };

    document.addEventListener("keydown", handleKeyDown);

    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousOverflow;
      previouslyFocused?.focus();
    };
  }, [isOpen, onClose]);

  if (!appointment) return null;

  const isPending = appointment.status === "pending";
  const canComplete =
    appointment.status === "confirmed" && isPast(appointment.end_time);

  return (
    <div className="fixed inset-0 z-50">
      <button
        type="button"
        aria-label="Close appointment details"
        tabIndex={-1}
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-ink/30"
      />

      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="appointment-detail-title"
        className="absolute right-0 top-0 flex h-full w-full max-w-md animate-slip-in flex-col bg-surface shadow-2xl"
      >
        <header className="flex items-center justify-between border-b border-line px-6 py-4">
          <h2
            id="appointment-detail-title"
            className="text-sm font-medium text-ink-soft"
          >
            Appointment details
          </h2>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close appointment details"
            className="inline-flex h-9 w-9 items-center justify-center rounded-full text-ink-soft transition-colors hover:bg-muted hover:text-ink"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              strokeLinecap="round"
              className="h-5 w-5"
              aria-hidden="true"
            >
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </header>

        <div className="flex-1 overflow-y-auto">
          <div className="px-6 pt-6">
            <p className="text-sm text-ink-soft">Appointment</p>
            <p className="font-serif text-2xl font-semibold leading-tight text-ink">
              {appointment.provider?.name ?? "Unknown doctor"}
            </p>
            <p className="mt-1 text-sm text-ink-soft">
              {appointment.provider?.specialization ?? "Specialization unavailable"}
              {" · "}
              {appointment.service?.name ?? "Unknown service"}
            </p>
          </div>

          <div className="relative my-5 border-t border-dashed border-line">
            <div
              className="absolute left-0 top-[-7px] h-[14px] w-[14px] -translate-x-1/2 rounded-full border border-line bg-surface"
              aria-hidden="true"
            />
            <div
              className="absolute right-0 top-[-7px] h-[14px] w-[14px] translate-x-1/2 rounded-full border border-line bg-surface"
              aria-hidden="true"
            />
          </div>

          <div className="px-6 pb-6">
            <p className="text-sm text-ink-soft">
              {formatDateLong(appointment.start_time)}
            </p>
            <p className="font-serif text-3xl font-semibold tabular-nums text-ink">
              {formatTimeRange(appointment.start_time, appointment.end_time)}
            </p>
            <div className="mt-3">
              <StatusBadge status={appointment.status} />
            </div>
          </div>

          <div className="space-y-6 border-t border-line px-6 py-5">
            <section aria-labelledby="detail-patient">
              <div id="detail-patient">
                <SectionHeading>Patient</SectionHeading>
              </div>
              <dl className="mt-2 divide-y divide-line/60">
                <DetailRow label="Name">
                  {appointment.patient?.name ?? "Unknown patient"}
                </DetailRow>
                <DetailRow label="Phone">
                  {appointment.patient?.phone ? (
                    <a
                      href={`tel:${appointment.patient.phone}`}
                      className="text-accent hover:text-accent-hover"
                    >
                      {appointment.patient.phone}
                    </a>
                  ) : (
                    "Not provided"
                  )}
                </DetailRow>
                <DetailRow label="Email">
                  {appointment.patient?.email ? (
                    <a
                      href={`mailto:${appointment.patient.email}`}
                      className="text-accent hover:text-accent-hover"
                    >
                      {appointment.patient.email}
                    </a>
                  ) : (
                    "Not provided"
                  )}
                </DetailRow>
              </dl>
            </section>

            <section aria-labelledby="detail-service">
              <div id="detail-service">
                <SectionHeading>Service</SectionHeading>
              </div>
              <dl className="mt-2 divide-y divide-line/60">
                <DetailRow label="Service">
                  {appointment.service?.name ?? "Unknown service"}
                </DetailRow>
                <DetailRow label="Duration">
                  {appointment.service
                    ? `${appointment.service.duration_minutes} min`
                    : "—"}
                </DetailRow>
                <DetailRow label="Price">
                  {appointment.service
                    ? formatPrice(appointment.service.price)
                    : "—"}
                </DetailRow>
                <DetailRow label="Doctor email">
                  {appointment.provider?.email ?? "Not provided"}
                </DetailRow>
              </dl>
            </section>

            <section aria-labelledby="detail-record">
              <div id="detail-record">
                <SectionHeading>Record</SectionHeading>
              </div>
              <dl className="mt-2 divide-y divide-line/60">
                <DetailRow label="Reference">
                  <span className="tabular-nums">#{appointment.id}</span>
                </DetailRow>
                <DetailRow label="Requested">
                  {formatDateTime(appointment.created_at)}
                </DetailRow>
                <DetailRow label="Start">
                  {formatDateTime(appointment.start_time)}
                </DetailRow>
                <DetailRow label="End">
                  {formatDateTime(appointment.end_time)}
                </DetailRow>
              </dl>
            </section>
          </div>
        </div>

        <footer className="border-t border-line px-6 py-4">
          {actionError && (
            <p
              role="alert"
              className="mb-3 rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger"
            >
              {actionError}
            </p>
          )}

          {isPending && (
            <div className="flex flex-col gap-2 sm:flex-row">
              <button
                type="button"
                onClick={() => onApprove(appointment.id)}
                disabled={busy}
                className="inline-flex h-10 flex-1 items-center justify-center rounded-lg bg-accent px-4 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:cursor-wait disabled:opacity-50"
              >
                {busy ? "Working…" : "Approve booking"}
              </button>
              <button
                type="button"
                onClick={() => onDecline(appointment.id)}
                disabled={busy}
                className="inline-flex h-10 flex-1 items-center justify-center rounded-lg border border-line px-4 text-sm font-medium text-danger transition-colors hover:bg-danger-soft disabled:cursor-wait disabled:opacity-50"
              >
                Decline
              </button>
            </div>
          )}

          {canComplete && (
            <button
              type="button"
              onClick={() => onComplete(appointment.id)}
              disabled={busy}
              className="inline-flex h-10 w-full items-center justify-center rounded-lg border border-line px-4 text-sm font-medium text-accent transition-colors hover:bg-accent-soft disabled:cursor-wait disabled:opacity-50"
            >
              {busy ? "Working…" : "Mark completed"}
            </button>
          )}

          {!isPending && !canComplete && (
            <p className="text-center text-sm text-ink-soft">
              {appointment.status === "cancelled"
                ? "This booking was declined."
                : appointment.status === "completed"
                  ? "This booking is completed."
                  : "This booking is confirmed."}
            </p>
          )}
        </footer>
      </section>
    </div>
  );
}
