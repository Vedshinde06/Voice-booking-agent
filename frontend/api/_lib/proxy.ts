/**
 * Provider portal proxy: validation and forwarding logic.
 *
 * Kept free of platform specifics so it can be unit tested. The Vercel function
 * in api/provider.ts only wires a Web Request into handleProviderProxy.
 *
 * The function has one fixed URL (/api/provider). The backend path travels in
 * the `__path` query parameter, e.g. /api/provider?__path=appointments/3, so no
 * dynamic routing is involved. `__path` itself is never forwarded upstream.
 *
 * Never log the passcode, the internal key or request bodies from this module.
 */
import crypto from "node:crypto";

export const PATH_PARAM = "__path";
export const MAX_BODY_BYTES = 10 * 1024;
export const UPSTREAM_TIMEOUT_MS = 60_000;
export const WRONG_PIN_DELAY_MS = 400;
export const PIN_HEADER = "x-provider-pin";

export const WAKING_UP_DETAIL = "The server is waking up. Try again in a minute.";

export interface ProxyEnv {
  PROVIDER_PIN?: string;
  BACKEND_URL?: string;
  INTERNAL_API_KEY?: string;
}

export interface ProxyDeps {
  fetch: typeof fetch;
  sleep: (ms: number) => Promise<void>;
  timeoutMs?: number;
}

const ALLOWED_METHODS = new Set(["GET", "PATCH"]);

/** Collection endpoints. The backend serves these at "<name>/". */
const COLLECTION_PATH = /^\/(providers|services|users|appointments)$/;
const APPOINTMENT_ITEM_PATH = /^\/appointments\/\d{1,12}$/;

export type RouteCheck =
  | { ok: true; upstreamPath: string }
  | { ok: false; status: number; detail: string };

/** Only plain path characters; anything else is refused before normalising. */
const SAFE_PATH = /^[A-Za-z0-9_\-/]*$/;

/**
 * Checks the `__path` value against the allowlist for the method.
 *
 * A missing value is a 400. One leading "/" is stripped, then any value with
 * "..", "%", "\\", "//" or a character outside [A-Za-z0-9_-/] is refused with
 * 403: no allowed path needs them. Collection routes get the trailing slash
 * the backend expects.
 */
export function checkRoute(method: string, rawPath: string | null): RouteCheck {
  const forbidden: RouteCheck = { ok: false, status: 403, detail: "Not allowed" };

  if (rawPath === null || rawPath.length === 0) {
    return { ok: false, status: 400, detail: "Missing __path" };
  }

  const path = rawPath.startsWith("/") ? rawPath.slice(1) : rawPath;
  if (
    path.includes("..") ||
    path.includes("%") ||
    path.includes("\\") ||
    path.includes("//") ||
    !SAFE_PATH.test(path)
  ) {
    return forbidden;
  }

  const segments = path.split("/").filter((segment) => segment.length > 0);
  const normalised = `/${segments.join("/")}`;

  if (method === "GET" && COLLECTION_PATH.test(normalised)) {
    return { ok: true, upstreamPath: `${normalised}/` };
  }
  if ((method === "GET" || method === "PATCH") && APPOINTMENT_ITEM_PATH.test(normalised)) {
    return { ok: true, upstreamPath: normalised };
  }
  return forbidden;
}

/** The request's query string without `__path`, with a leading "?" if non-empty. */
export function forwardedQuery(url: URL): string {
  const params = new URLSearchParams(url.searchParams);
  params.delete(PATH_PARAM);
  const query = params.toString();
  return query ? `?${query}` : "";
}

function sha256(value: string): Buffer {
  return crypto.createHash("sha256").update(value, "utf8").digest();
}

/** Constant-time passcode compare on equal-length digests. */
export function pinMatches(provided: string, expected: string): boolean {
  return crypto.timingSafeEqual(sha256(provided), sha256(expected));
}

function json(status: number, body: unknown): Response {
  return new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    },
  });
}

function detail(status: number, message: string): Response {
  return json(status, { detail: message });
}

async function readLimitedBody(request: Request): Promise<string | "too_large"> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) {
    return "too_large";
  }
  const text = await request.text();
  if (Buffer.byteLength(text, "utf8") > MAX_BODY_BYTES) {
    return "too_large";
  }
  return text;
}

export async function handleProviderProxy(
  request: Request,
  env: ProxyEnv,
  deps: ProxyDeps
): Promise<Response> {
  const method = request.method.toUpperCase();
  if (!ALLOWED_METHODS.has(method)) {
    return new Response(JSON.stringify({ detail: "Method not allowed" }), {
      status: 405,
      headers: { "Content-Type": "application/json", Allow: "GET, PATCH" },
    });
  }

  const { PROVIDER_PIN, BACKEND_URL, INTERNAL_API_KEY } = env;
  if (!PROVIDER_PIN || !BACKEND_URL || !INTERNAL_API_KEY) {
    return detail(500, "Proxy is not configured");
  }

  const providedPin = request.headers.get(PIN_HEADER);
  if (providedPin === null || providedPin.length === 0) {
    return detail(401, "Passcode required");
  }
  if (!pinMatches(providedPin, PROVIDER_PIN)) {
    await deps.sleep(WRONG_PIN_DELAY_MS);
    return detail(401, "Wrong passcode");
  }

  const url = new URL(request.url);
  const route = checkRoute(method, url.searchParams.get(PATH_PARAM));
  if (!route.ok) {
    return detail(route.status, route.detail);
  }

  let body: string | undefined;
  if (method === "PATCH") {
    const raw = await readLimitedBody(request);
    if (raw === "too_large") {
      return detail(413, "Request body too large");
    }
    try {
      body = JSON.stringify(JSON.parse(raw));
    } catch {
      return detail(400, "Request body must be JSON");
    }
  }

  const target = `${BACKEND_URL.replace(/\/+$/, "")}${route.upstreamPath}${forwardedQuery(url)}`;

  let upstream: Response;
  try {
    // Only these headers go upstream: no client headers, cookies or passcode.
    upstream = await deps.fetch(target, {
      method,
      headers: {
        "X-Internal-Key": INTERNAL_API_KEY,
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body,
      redirect: "manual",
      signal: AbortSignal.timeout(deps.timeoutMs ?? UPSTREAM_TIMEOUT_MS),
    });
  } catch {
    return detail(502, WAKING_UP_DETAIL);
  }

  if (upstream.status === 204) {
    return json(204, null);
  }

  const text = await upstream.text().catch(() => "");

  // Defence in depth: never relay a response that carries a secret.
  if (text.includes(INTERNAL_API_KEY)) {
    return detail(502, "Upstream response was withheld");
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    // A gateway page from the host while the backend starts.
    if (upstream.status >= 502 && upstream.status <= 504) {
      return detail(502, WAKING_UP_DETAIL);
    }
    parsed = { detail: `Request failed (${upstream.status})` };
  }
  return json(upstream.status, parsed);
}
