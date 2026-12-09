/**
 * Left rail: scope summary, status counts and status filter.
 */
import { cn } from "@/lib/utils";
import type { PortalStats } from "../hooks/useProviderPortal";
import type { AppointmentStatus, StatusFilter } from "../types";

interface StatsPanelProps {
  stats: PortalStats;
  statusFilter: StatusFilter;
  onStatusFilterChange: (filter: StatusFilter) => void;
  scopeLabel: string;
}

interface StatusOption {
  value: StatusFilter;
  label: string;
  count: number;
  dotClass: string;
}

const STAT_TILES: Array<{
  status: AppointmentStatus;
  label: string;
  tone: string;
}> = [
  { status: "pending", label: "Pending", tone: "text-pending" },
  { status: "confirmed", label: "Confirmed", tone: "text-accent" },
  { status: "completed", label: "Completed", tone: "text-ink-soft" },
  { status: "cancelled", label: "Cancelled", tone: "text-danger" },
];

const DOT_CLASSES: Record<StatusFilter, string> = {
  all: "bg-ink-soft",
  pending: "bg-pending",
  confirmed: "bg-accent",
  completed: "bg-ink-soft",
  cancelled: "bg-danger",
};

export function StatsPanel({
  stats,
  statusFilter,
  onStatusFilterChange,
  scopeLabel,
}: StatsPanelProps) {
  const statusOptions: StatusOption[] = [
    { value: "all", label: "All bookings", count: stats.total, dotClass: DOT_CLASSES.all },
    { value: "pending", label: "Pending", count: stats.pending, dotClass: DOT_CLASSES.pending },
    { value: "confirmed", label: "Confirmed", count: stats.confirmed, dotClass: DOT_CLASSES.confirmed },
    { value: "completed", label: "Completed", count: stats.completed, dotClass: DOT_CLASSES.completed },
    { value: "cancelled", label: "Cancelled", count: stats.cancelled, dotClass: DOT_CLASSES.cancelled },
  ];

  return (
    <div>
      <h1 className="font-serif text-3xl font-semibold leading-tight text-ink">
        Appointments
      </h1>
      <p className="mt-2 text-sm text-ink-soft">
        Review booking requests and confirm them for your patients.
      </p>
      <p className="mt-1 text-xs text-ink-soft">{scopeLabel}</p>

      <dl className="mt-6 grid grid-cols-2 gap-3">
        {STAT_TILES.map((tile) => (
          <div
            key={tile.status}
            className="rounded-xl border border-line bg-surface p-3"
          >
            <dt className="text-xs text-ink-soft">{tile.label}</dt>
            <dd
              className={cn(
                "mt-1 font-serif text-2xl font-semibold tabular-nums",
                tile.tone
              )}
            >
              {stats[tile.status]}
            </dd>
          </div>
        ))}
      </dl>

      <div className="mt-8">
        <h2 className="text-xs font-medium uppercase tracking-wide text-ink-soft">
          Filter by status
        </h2>
        <div
          role="tablist"
          aria-label="Filter appointments by status"
          className="mt-3 space-y-1"
        >
          {statusOptions.map((option) => {
            const isActive = statusFilter === option.value;

            return (
              <button
                key={option.value}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => onStatusFilterChange(option.value)}
                className={cn(
                  "flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
                  isActive
                    ? "bg-accent-soft font-medium text-ink"
                    : "text-ink-soft hover:bg-muted hover:text-ink"
                )}
              >
                <span className="flex items-center gap-2">
                  <span
                    className={cn("h-2 w-2 rounded-full", option.dotClass)}
                    aria-hidden="true"
                  />
                  {option.label}
                </span>
                <span className="text-xs tabular-nums text-ink-soft">
                  {option.count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <p className="mt-8 text-xs text-ink-soft">
        Demo project. Confirm bookings with care — there is no audit log yet.
      </p>
    </div>
  );
}
