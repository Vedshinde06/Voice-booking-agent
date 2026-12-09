/**
 * Formatting helpers for the provider portal. All display times are rendered
 * in Asia/Kolkata, matching the patient-facing UI.
 */
import type { AppointmentView, DateScope } from "../types";

const TIME_ZONE = "Asia/Kolkata";
const IST_OFFSET_MS = 5.5 * 60 * 60 * 1000;

export const DAY_MS = 24 * 60 * 60 * 1000;

/** Parse an API timestamp, treating invalid values as epoch zero. */
export function parseIso(value: string): number {
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? 0 : parsed;
}

export function isPast(endTime: string): boolean {
  return parseIso(endTime) < Date.now();
}

export function startOfIstDay(timestamp: number): number {
  const shifted = new Date(timestamp + IST_OFFSET_MS);
  return (
    Date.UTC(
      shifted.getUTCFullYear(),
      shifted.getUTCMonth(),
      shifted.getUTCDate()
    ) - IST_OFFSET_MS
  );
}

export function isInDateScope(value: string, scope: DateScope): boolean {
  if (scope === "all") return true;

  const timestamp = parseIso(value);
  if (timestamp === 0) return false;

  if (scope === "today") {
    const start = startOfIstDay(Date.now());
    return timestamp >= start && timestamp < start + DAY_MS;
  }

  return scope === "upcoming" ? timestamp >= Date.now() : timestamp < Date.now();
}

export function istDayKey(value: string | number | Date): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "unknown";

  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);

  const part = (type: string) =>
    parts.find((item) => item.type === type)?.value ?? "";

  return `${part("year")}-${part("month")}-${part("day")}`;
}

function dateFromDayKey(key: string): Date | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(key)) return null;
  return new Date(`${key}T12:00:00+05:30`);
}

export function dayHeading(key: string): string {
  const today = istDayKey(new Date());
  if (key === today) return "Today";
  if (key === istDayKey(Date.now() + DAY_MS)) return "Tomorrow";
  if (key === istDayKey(Date.now() - DAY_MS)) return "Yesterday";

  const date = dateFromDayKey(key);
  if (!date) return "Unknown date";

  const sameYear = key.slice(0, 4) === today.slice(0, 4);
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: TIME_ZONE,
    weekday: "short",
    day: "numeric",
    month: "short",
    year: sameYear ? undefined : "numeric",
  }).format(date);
}

export interface DayGroup {
  key: string;
  heading: string;
  appointments: AppointmentView[];
}

/** Group already-sorted appointments by IST calendar day. */
export function groupAppointmentsByDay(
  appointments: AppointmentView[]
): DayGroup[] {
  const groups = new Map<string, DayGroup>();

  for (const appointment of appointments) {
    const key = istDayKey(appointment.start_time);
    let group = groups.get(key);
    if (!group) {
      group = { key, heading: dayHeading(key), appointments: [] };
      groups.set(key, group);
    }
    group.appointments.push(appointment);
  }

  return Array.from(groups.values());
}

function format(value: string | Date, options: Intl.DateTimeFormatOptions): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "—";

  return new Intl.DateTimeFormat("en-IN", {
    timeZone: TIME_ZONE,
    ...options,
  }).format(date);
}

export function formatTime(value: string | Date): string {
  return format(value, {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

export function formatTimeRange(startTime: string, endTime: string): string {
  return `${formatTime(startTime)} – ${formatTime(endTime)}`;
}

export function formatDateLong(value: string | Date): string {
  return format(value, {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

export function formatDateTime(value: string | Date): string {
  return format(value, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

export function formatPrice(value: number): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "—";

  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(amount);
}
