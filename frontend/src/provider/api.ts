/**
 * Typed client for the provider portal APIs.
 *
 * All requests are same-origin so the browser never issues a cross-origin PATCH,
 * which the backend CORS policy does not allow. In development they go through
 * the Vite proxy (`/provider-api`); in production through the passcode-gated
 * Vercel function (`/api/provider?__path=...`), which adds the backend key
 * server-side. See ./url.ts for the URL shapes.
 */
import type { Appointment, AppointmentStatus, Patient, Provider, Service } from "./types";
import { buildProviderUrl } from "./url";

/** Only production needs a passcode; the dev proxy is local. */
export const PASSCODE_REQUIRED = import.meta.env.PROD;

// The production backend may need up to a minute to wake up.
const REQUEST_TIMEOUT_MS = import.meta.env.PROD ? 65_000 : 10_000;

const PASSCODE_STORAGE_KEY = "provider_portal_passcode";
const WAKING_UP_MESSAGE = "The server is waking up. Try again in a minute.";

export function getPasscode(): string | null {
  try {
    return window.sessionStorage.getItem(PASSCODE_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setPasscode(passcode: string): void {
  try {
    window.sessionStorage.setItem(PASSCODE_STORAGE_KEY, passcode);
  } catch {
    // Storage unavailable: the portal stays locked.
  }
}

export function clearPasscode(): void {
  try {
    window.sessionStorage.removeItem(PASSCODE_STORAGE_KEY);
  } catch {
    // Nothing stored.
  }
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

/** Called when the proxy rejects the passcode; returns an unsubscribe. */
export function onUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

export class ProviderApiError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ProviderApiError";
    this.status = status;
    this.code = code;
  }
}

function extractError(status: number, body: unknown): ProviderApiError {
  if (status === 502 || status === 504) {
    return new ProviderApiError(WAKING_UP_MESSAGE, status);
  }

  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;

    if (typeof detail === "string") {
      return new ProviderApiError(detail, status);
    }

    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: unknown };
      const message = typeof first?.msg === "string" ? first.msg : "Validation failed";
      return new ProviderApiError(message, status);
    }

    if (detail && typeof detail === "object") {
      const parsed = detail as { message?: unknown; code?: unknown };
      const message = typeof parsed.message === "string" ? parsed.message : "Request failed";
      const code = typeof parsed.code === "string" ? parsed.code : undefined;
      return new ProviderApiError(message, status, code);
    }
  }

  return new ProviderApiError(`Request failed (${status})`, status);
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  signal?: AbortSignal
): Promise<T> {
  const controller = new AbortController();
  const abortFromCaller = () => controller.abort();
  signal?.addEventListener("abort", abortFromCaller);

  const timeout = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

  const passcodeHeader: Record<string, string> = {};
  if (PASSCODE_REQUIRED) {
    const passcode = getPasscode();
    if (passcode) passcodeHeader["x-provider-pin"] = passcode;
  }

  try {
    const response = await fetch(buildProviderUrl(path, import.meta.env.PROD), {
      ...options,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        ...passcodeHeader,
        ...(options.headers ?? {}),
      },
    });

    if (PASSCODE_REQUIRED && response.status === 401) {
      clearPasscode();
      unauthorizedListeners.forEach((listener) => listener());
    }

    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw extractError(response.status, body);
    }

    if (response.status === 204) {
      return undefined as T;
    }

    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ProviderApiError) {
      throw error;
    }
    if (signal?.aborted) {
      throw new DOMException("Request aborted", "AbortError");
    }
    if (isAbortError(error)) {
      throw new ProviderApiError("Request timed out. Check the backend and try again.", 0);
    }
    throw new ProviderApiError("Could not reach the server. Check the backend and try again.", 0);
  } finally {
    window.clearTimeout(timeout);
    signal?.removeEventListener("abort", abortFromCaller);
  }
}

export function listProviders(signal?: AbortSignal): Promise<Provider[]> {
  return request<Provider[]>("/providers?active_only=true&limit=1000", {}, signal);
}

export function listPatients(signal?: AbortSignal): Promise<Patient[]> {
  return request<Patient[]>("/users?limit=1000", {}, signal);
}

/**
 * Services are fetched per provider so the portal only loads services for the
 * doctors it can select. Provider lists are small, so this stays cheap.
 */
export async function listServicesForProviders(
  providerIds: number[],
  signal?: AbortSignal
): Promise<Service[]> {
  if (providerIds.length === 0) return [];

  const batches = await Promise.all(
    providerIds.map((providerId) =>
      request<Service[]>(
        `/services?provider_id=${providerId}&limit=1000`,
        {},
        signal
      )
    )
  );

  return batches.flat();
}

export function listAppointments(signal?: AbortSignal): Promise<Appointment[]> {
  return request<Appointment[]>("/appointments?limit=1000", {}, signal);
}

export function updateAppointmentStatus(
  appointmentId: number,
  status: AppointmentStatus,
  signal?: AbortSignal
): Promise<Appointment> {
  return request<Appointment>(
    `/appointments/${appointmentId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ status }),
    },
    signal
  );
}
