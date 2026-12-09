/**
 * Scrollable appointment queue grouped by IST calendar day.
 */
import { AppointmentCard } from "./AppointmentCard";
import { groupAppointmentsByDay } from "../utils/format";
import type { AppointmentView, StatusFilter } from "../types";

interface AppointmentQueueProps {
  appointments: AppointmentView[];
  statusFilter: StatusFilter;
  search: string;
  loading: boolean;
  error: string | null;
  lastUpdated: Date | null;
  pendingActionId: number | null;
  showProviderName: boolean;
  onOpen: (appointment: AppointmentView) => void;
  onApprove: (appointmentId: number) => void;
  onDecline: (appointmentId: number) => void;
  onComplete: (appointmentId: number) => void;
  onRetry: () => void;
}

function LoadingRows() {
  return (
    <div className="space-y-3" aria-label="Loading appointments">
      {[0, 1, 2, 3].map((index) => (
        <div
          key={index}
          className="animate-pulse rounded-xl border border-line bg-surface p-4"
        >
          <div className="flex items-start gap-4">
            <div className="h-10 w-20 rounded bg-muted" />
            <div className="flex-1 space-y-2">
              <div className="h-4 w-40 rounded bg-muted" />
              <div className="h-3 w-28 rounded bg-muted" />
              <div className="h-3 w-52 rounded bg-muted" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function EmptyState({
  statusFilter,
  hasSearch,
}: {
  statusFilter: StatusFilter;
  hasSearch: boolean;
}) {
  const copy: Record<StatusFilter, { title: string; description: string }> = {
    all: {
      title: "No bookings yet",
      description: "Patient bookings will appear here as soon as they are requested.",
    },
    pending: {
      title: "No pending bookings",
      description: "You're all caught up. New requests will appear here automatically after a refresh.",
    },
    confirmed: {
      title: "No confirmed bookings",
      description: "Approve a pending request and it will show up here.",
    },
    completed: {
      title: "No completed bookings",
      description: "Confirmed appointments can be marked completed after they end.",
    },
    cancelled: {
      title: "No cancelled bookings",
      description: "Declined bookings will be listed here.",
    },
  };

  const message = hasSearch
    ? {
        title: "No matching bookings",
        description: "Try a different name, phone number, doctor or service.",
      }
    : copy[statusFilter];

  return (
    <div className="flex h-full flex-col items-center justify-center px-6 py-12 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-muted text-ink-soft">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth={1.5}
          strokeLinecap="round"
          strokeLinejoin="round"
          className="h-6 w-6"
          aria-hidden="true"
        >
          <rect x="3" y="5" width="18" height="16" rx="2" />
          <path d="M16 3v4M8 3v4M3 11h18" />
        </svg>
      </span>
      <h2 className="mt-4 font-serif text-xl font-semibold text-ink">
        {message.title}
      </h2>
      <p className="mt-1 max-w-sm text-sm text-ink-soft">{message.description}</p>
    </div>
  );
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div
      className="flex h-full flex-col items-center justify-center px-6 py-12 text-center"
      role="alert"
    >
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-danger-soft text-danger">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth={1.5}
          strokeLinecap="round"
          strokeLinejoin="round"
          className="h-6 w-6"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9" />
          <path d="M12 8v5M12 16h.01" />
        </svg>
      </span>
      <h2 className="mt-4 font-serif text-xl font-semibold text-ink">
        Could not load bookings
      </h2>
      <p className="mt-1 max-w-sm text-sm text-ink-soft">{message}</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-5 inline-flex h-10 items-center rounded-lg bg-accent px-4 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
      >
        Try again
      </button>
    </div>
  );
}

export function AppointmentQueue({
  appointments,
  statusFilter,
  search,
  loading,
  error,
  lastUpdated,
  pendingActionId,
  showProviderName,
  onOpen,
  onApprove,
  onDecline,
  onComplete,
  onRetry,
}: AppointmentQueueProps) {
  const isInitialLoad = loading && lastUpdated === null;
  const groups = groupAppointmentsByDay(appointments);

  if (isInitialLoad) {
    return (
      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-6">
        <LoadingRows />
      </div>
    );
  }

  if (error && lastUpdated === null) {
    return <ErrorState message={error} onRetry={onRetry} />;
  }

  if (appointments.length === 0) {
    return (
      <EmptyState
        statusFilter={statusFilter}
        hasSearch={search.trim().length > 0}
      />
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-6">
      <div className="space-y-6">
        {groups.map((group) => (
          <section key={group.key} aria-label={group.heading}>
            <div className="sticky top-0 z-10 -mx-4 mb-3 border-b border-line/70 bg-surface/95 px-4 py-2 backdrop-blur-sm sm:-mx-6 sm:px-6">
              <h2 className="text-xs font-medium uppercase tracking-wide text-ink-soft">
                {group.heading}
                <span className="ml-2 tabular-nums normal-case text-ink-soft/70">
                  {group.appointments.length}
                </span>
              </h2>
            </div>

            <div className="space-y-3">
              {group.appointments.map((appointment) => (
                <AppointmentCard
                  key={appointment.id}
                  appointment={appointment}
                  showProviderName={showProviderName}
                  busy={pendingActionId === appointment.id}
                  onOpen={() => onOpen(appointment)}
                  onApprove={() => onApprove(appointment.id)}
                  onDecline={() => onDecline(appointment.id)}
                  onComplete={() => onComplete(appointment.id)}
                />
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
