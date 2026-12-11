/**
 * Turns failed chat / voice-session requests into something safe to show.
 *
 * "Limit reached" means a daily demo cap ran out: the backend's detail says
 * the daily (voice) demo limit has been reached. Only that gets the friendly
 * limit card. Other 429s (per-minute throttle, conversation length cap) are
 * a "notice": a calm, neutral message that keeps Retry / New chat.
 * Everything else is an error with a short plain message, never raw JSON/HTML/stack.
 * No imports, so Node tests can load it directly.
 */

export const LIMIT_STATUS = 429;

export const NEUTRAL_ERROR_MESSAGE =
  "Something went wrong on our side. Please try again in a moment.";

/** For a 429 that is not a daily cap and whose detail can't be shown. */
export const BUSY_MESSAGE = "Lots of requests right now. Please wait a moment and try again.";

/** Detail text the backend sends with its daily-cap 429s (chat and voice). */
const LIMIT_DETAIL_PATTERN = /daily (voice )?demo limit has been reached/i;

/** A non-OK HTTP response from our backend. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string | null;

  constructor(status: number, detail: string | null) {
    super(detail ?? `Request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

/** Pulls FastAPI's `detail` out of a parsed error body, if it is readable. */
export function extractDetail(body: unknown): string | null {
  if (!body || typeof body !== "object") return null;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  // Validation errors: detail is an array of { msg }.
  if (Array.isArray(detail)) {
    const msg = (detail[0] as { msg?: unknown } | undefined)?.msg;
    if (typeof msg === "string") return msg;
  }
  return null;
}

/** True only for the daily demo caps (chat or voice), whatever the status. */
export function isLimitResponse(detail: string | null): boolean {
  return detail !== null && LIMIT_DETAIL_PATTERN.test(detail);
}

/** True for a short, human sentence; false for JSON, HTML, stack traces or empty text. */
export function isSafeMessage(text: string | null | undefined): text is string {
  if (!text) return false;
  const trimmed = text.trim();
  if (!trimmed || trimmed.length > 200) return false;
  if (/[{}<>[\]]/.test(trimmed)) return false;
  if (/traceback|exception|\bat\s+\S+\s*\(|\n\s+at\s|stack/i.test(trimmed)) return false;
  return true;
}

export type FailureView =
  | { kind: "limit" }
  | { kind: "notice"; message: string }
  | { kind: "error"; message: string };

/** Decides what the UI shows for a failed request. */
export function describeFailure(err: unknown): FailureView {
  if (err instanceof ApiError) {
    if (isLimitResponse(err.detail)) return { kind: "limit" };
    if (err.status === LIMIT_STATUS) {
      return { kind: "notice", message: isSafeMessage(err.detail) ? err.detail : BUSY_MESSAGE };
    }
    return {
      kind: "error",
      message: isSafeMessage(err.detail) ? err.detail : NEUTRAL_ERROR_MESSAGE,
    };
  }
  // Network failures (fetch TypeError) and anything unexpected.
  return { kind: "error", message: NEUTRAL_ERROR_MESSAGE };
}

/** Reads a non-OK response into an ApiError without ever throwing itself. */
export async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null);
  return new ApiError(response.status, extractDetail(body));
}
