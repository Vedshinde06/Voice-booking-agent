/**
 * Single message bubble — user or assistant, with optional appointment slip.
 */

import ReactMarkdown from "react-markdown";
import { cn } from "@/lib/utils";
import type { Message } from "../types";
import { slipReferenceLabel } from "./slip";

interface MessageBubbleProps {
  message: Message;
  index?: number;
}

// Track which booking IDs have already rendered a slip to avoid duplicates
const renderedBookingIds = new Set<number>();

function formatDateTime(isoString: string | null | undefined): { date: string; time: string } | null {
  if (!isoString) return null;
  try {
    const date = new Date(isoString);
    if (isNaN(date.getTime())) return null;
    const dateStr = new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata",
      weekday: "long",
      day: "numeric",
      month: "long",
    }).format(date);
    const timeStr = new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata",
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    }).format(date);
    return { date: dateStr, time: timeStr };
  } catch {
    return null;
  }
}

export function AppointmentSlip({
  booking,
  showStatus = true,
}: {
  booking: Message["booking"];
  /** Show the "Pending approval" stamp. Off for the landing page sample. */
  showStatus?: boolean;
}) {
  if (!booking) return null;

  // New backend returns booking with these keys: id, provider_name, specialization, service_name, start_time, end_time, status
  // Only render slip if provider_name and start_time are present
  if (!booking.provider_name || !booking.start_time) {
    console.warn("[AppointmentSlip] Missing provider_name or start_time, skipping slip render");
    return null;
  }

  // Avoid duplicate slips for the same booking id
  if (booking.id && renderedBookingIds.has(booking.id)) {
    return null;
  }

  const dateTime = formatDateTime(booking.start_time);
  if (!dateTime) return null;

  // Mark this booking as rendered
  if (booking.id) {
    renderedBookingIds.add(booking.id);
  }

  const referenceLabel = slipReferenceLabel(booking.id);

  // Build the second line: specialization, then service_name if different
  const secondLine = booking.specialization
    ? booking.service_name && booking.service_name !== booking.specialization
      ? `${booking.specialization} · ${booking.service_name}`
      : booking.specialization
    : booking.service_name ?? "";

  return (
    <div
      className="mt-4 max-w-[420px] bg-surface border border-line rounded-[6px] overflow-hidden relative animate-slip-in"
      role="region"
      aria-label="Appointment confirmation"
    >
      {/* Top section */}
      <div className="p-5">
        <p className="text-sm text-ink-soft mb-1">Appointment</p>
        <p className="font-serif text-2xl font-semibold text-ink mb-1">
          {booking.provider_name}
        </p>
        {secondLine && (
          <p className="text-sm text-ink-soft">{secondLine}</p>
        )}
      </div>

      {/* Dashed divider with tear circles */}
      <div className="relative border-t border-dashed border-line">
        <div
          className="absolute left-0 top-[-7px] w-[14px] h-[14px] bg-surface border border-line rounded-full -translate-x-1/2"
          aria-hidden="true"
        />
        <div
          className="absolute right-0 top-[-7px] w-[14px] h-[14px] bg-surface border border-line rounded-full translate-x-1/2"
          aria-hidden="true"
        />
      </div>

      {/* Bottom section */}
      <div className="p-5 flex justify-between items-end">
        <div>
          <p className="text-sm text-ink-soft mb-0.5">{dateTime.date}</p>
          <p className="font-serif text-3xl font-semibold text-ink tabular-nums">
            {dateTime.time}
          </p>
          {referenceLabel && (
            <p className="text-xs text-ink-soft mt-1">{referenceLabel}</p>
          )}
        </div>
        {showStatus && (
          <div
            className="inline-block border-2 border-pending text-pending bg-pending-soft rounded-sm px-2 py-0.5 text-xs font-semibold rotate-[-3deg] origin-center"
            style={{ transform: "rotate(-3deg)" }}
          >
            Pending approval
          </div>
        )}
      </div>
    </div>
  );
}

export function MessageBubble({ message, index = 0 }: MessageBubbleProps) {
  const isUser = message.role === "user";

  return (
    <div
      className={cn("flex w-full animate-in", isUser ? "justify-end" : "justify-start")}
      style={{ animationDelay: `${Math.min(index * 40, 200)}ms` }}
      role="log"
      aria-live="polite"
    >
      <div
        className={cn(
          "max-w-[88%] text-[16px] leading-relaxed",
          isUser
            ? "ml-auto max-w-[75%] bg-accent-soft text-ink rounded-xl rounded-tr-sm px-4 py-2.5 whitespace-pre-wrap"
            : "mr-auto"
        )}
      >
        {isUser ? (
          <p>{message.content}</p>
        ) : (
          <>
            <div className="prose-custom">
              <ReactMarkdown>{message.content}</ReactMarkdown>
            </div>
            <AppointmentSlip booking={message.booking ?? null} />
          </>
        )}
      </div>
    </div>
  );
}