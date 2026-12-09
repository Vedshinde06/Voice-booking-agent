/**
 * Search, date scope, refresh and result count for the appointment queue.
 */
import { cn } from "@/lib/utils";
import type { DateScope } from "../types";
import { formatTime } from "../utils/format";

interface AppointmentToolbarProps {
  search: string;
  onSearchChange: (value: string) => void;
  dateScope: DateScope;
  onDateScopeChange: (scope: DateScope) => void;
  onRefresh: () => void;
  loading: boolean;
  lastUpdated: Date | null;
  resultCount: number;
  totalCount: number;
}

const DATE_SCOPES: Array<{ value: DateScope; label: string }> = [
  { value: "all", label: "All dates" },
  { value: "today", label: "Today" },
  { value: "upcoming", label: "Upcoming" },
  { value: "past", label: "Past" },
];

export function AppointmentToolbar({
  search,
  onSearchChange,
  dateScope,
  onDateScopeChange,
  onRefresh,
  loading,
  lastUpdated,
  resultCount,
  totalCount,
}: AppointmentToolbarProps) {
  return (
    <div className="border-b border-line px-4 py-4 sm:px-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <span
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-soft"
            aria-hidden="true"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              strokeLinecap="round"
              className="h-4 w-4"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="M21 21l-4.3-4.3" />
            </svg>
          </span>
          <input
            type="search"
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder="Search patient, phone, doctor or service"
            aria-label="Search appointments"
            className="h-10 w-full rounded-lg border border-line bg-surface pl-9 pr-3 text-sm text-ink placeholder:text-ink-soft focus:border-accent"
          />
        </div>

        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          aria-busy={loading}
          className="inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-lg border border-line px-4 text-sm font-medium text-ink transition-colors hover:border-accent hover:text-accent disabled:cursor-wait disabled:opacity-60"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            className={cn("h-4 w-4", loading && "animate-spin")}
            aria-hidden="true"
          >
            <path d="M21 12a9 9 0 1 1-2.64-6.36" />
            <path d="M21 3v6h-6" />
          </svg>
          {loading ? "Refreshing" : "Refresh"}
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex flex-wrap gap-1.5">
          {DATE_SCOPES.map((scope) => {
            const isActive = dateScope === scope.value;

            return (
              <button
                key={scope.value}
                type="button"
                aria-pressed={isActive}
                onClick={() => onDateScopeChange(scope.value)}
                className={cn(
                  "h-8 rounded-full px-3 text-xs font-medium transition-colors",
                  isActive
                    ? "bg-accent-soft text-accent"
                    : "text-ink-soft hover:bg-muted hover:text-ink"
                )}
              >
                {scope.label}
              </button>
            );
          })}
        </div>

        <p className="text-xs text-ink-soft" aria-live="polite">
          {resultCount} of {totalCount} bookings
          {lastUpdated ? ` · updated ${formatTime(lastUpdated)}` : ""}
        </p>
      </div>
    </div>
  );
}
