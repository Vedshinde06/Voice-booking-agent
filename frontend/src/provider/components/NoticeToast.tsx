/**
 * Fixed notification toast for action results and refresh failures.
 */
import { cn } from "@/lib/utils";

interface NoticeToastProps {
  tone: "success" | "error";
  message: string;
  onDismiss: () => void;
}

export function NoticeToast({ tone, message, onDismiss }: NoticeToastProps) {
  const isError = tone === "error";

  return (
    <div
      className="fixed right-4 top-20 z-[70] w-[calc(100%-2rem)] max-w-sm"
      role={isError ? "alert" : "status"}
      aria-live="polite"
    >
      <div
        className={cn(
          "flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-sm shadow-sm",
          isError
            ? "border-danger/30 bg-danger-soft text-danger"
            : "border-accent/30 bg-accent-soft text-ink"
        )}
      >
        <span>{message}</span>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss notification"
          className="shrink-0 text-current/70 hover:text-current"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            strokeLinecap="round"
            className="h-4 w-4"
            aria-hidden="true"
          >
            <path d="M18 6L6 18M6 6l12 12" />
          </svg>
        </button>
      </div>
    </div>
  );
}
