import crypto from "node:crypto";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  MAX_BODY_BYTES,
  WAKING_UP_DETAIL,
  WRONG_PIN_DELAY_MS,
  checkRoute,
  handleProviderProxy,
  pinMatches,
  type ProxyEnv,
} from "../api/_lib/proxy.js";

// Fake values for tests only.
const ENV: ProxyEnv = {
  PROVIDER_PIN: "test-pin-4821",
  BACKEND_URL: "https://backend.test/",
  INTERNAL_API_KEY: "test-internal-key-9f3c",
};

const ENDPOINT = "https://portal.test/api/provider";

type FetchArgs = [string, RequestInit];

function makeDeps(upstream: () => Response | Promise<Response> = () => jsonResponse(200, [])) {
  const calls: FetchArgs[] = [];
  const sleeps: number[] = [];
  const deps = {
    fetch: vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      calls.push([String(input), init ?? {}]);
      return upstream();
    }) as unknown as typeof fetch,
    sleep: vi.fn(async (ms: number) => {
      sleeps.push(ms);
    }),
  };
  return { deps, calls, sleeps };
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/**
 * Builds a request to the fixed function. `path` is the backend path with an
 * optional query, e.g. "/services?limit=5"; it becomes `__path` plus the query.
 */
function req(path: string, init: RequestInit & { pin?: string | null } = {}): Request {
  const [pathPart, query] = path.split("?", 2);
  const search = new URLSearchParams(query ?? "");
  const url = new URL(ENDPOINT);
  url.searchParams.set("__path", pathPart);
  for (const [key, value] of search) url.searchParams.append(key, value);
  return rawReq(url.toString(), init);
}

/** A request to an exact URL, for cases `req` cannot express. */
function rawReq(url: string, init: RequestInit & { pin?: string | null } = {}): Request {
  const { pin = ENV.PROVIDER_PIN, headers, ...rest } = init;
  const all = new Headers(headers);
  if (pin !== null) all.set("x-provider-pin", pin as string);
  return new Request(url, { ...rest, headers: all });
}

async function bodyOf(response: Response): Promise<unknown> {
  const text = await response.text();
  return text ? JSON.parse(text) : null;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("passcode", () => {
  it("rejects a missing passcode with 401", async () => {
    const { deps, calls } = makeDeps();
    const res = await handleProviderProxy(req("/providers", { pin: null }), ENV, deps);
    expect(res.status).toBe(401);
    expect(calls).toHaveLength(0);
  });

  it("rejects a wrong passcode with 401 after a delay", async () => {
    const { deps, calls, sleeps } = makeDeps();
    const res = await handleProviderProxy(req("/providers", { pin: "nope" }), ENV, deps);
    expect(res.status).toBe(401);
    expect(sleeps).toEqual([WRONG_PIN_DELAY_MS]);
    expect(calls).toHaveLength(0);
  });

  it("lets the right passcode through", async () => {
    const { deps, calls, sleeps } = makeDeps();
    const res = await handleProviderProxy(req("/providers"), ENV, deps);
    expect(res.status).toBe(200);
    expect(sleeps).toEqual([]);
    expect(calls).toHaveLength(1);
  });

  it("compares with crypto.timingSafeEqual, not ===", async () => {
    const spy = vi.spyOn(crypto, "timingSafeEqual");
    expect(pinMatches("abc", "abc")).toBe(true);
    expect(pinMatches("abc", "abcd")).toBe(false);
    expect(spy).toHaveBeenCalledTimes(2);
    for (const [a, b] of spy.mock.calls) {
      expect((a as Buffer).length).toBe((b as Buffer).length);
    }

    const { deps } = makeDeps();
    await handleProviderProxy(req("/providers"), ENV, deps);
    expect(spy).toHaveBeenCalledTimes(3);
  });
});

describe("method and path checks", () => {
  it.each(["POST", "DELETE"])("returns 405 for %s", async (method) => {
    const { deps, calls } = makeDeps();
    const res = await handleProviderProxy(req("/appointments/1", { method }), ENV, deps);
    expect(res.status).toBe(405);
    expect(calls).toHaveLength(0);
  });

  it.each([
    "appointments/../x",
    "appointments/../users",
    "../openapi.json",
    "appointments/%2e%2e/x",
    "appointments%2F1",
    "appointments\\1",
    "appointments//1",
    "appointments/1?x=1",
    "appointments/1 ",
    "openapi.json",
    "agent/chat",
    "appointments/1/cancel",
    "appointments/abc",
    "https://evil.test/appointments",
    "/",
  ])("checkRoute refuses %s with 403", (path) => {
    expect(checkRoute("GET", path)).toMatchObject({ ok: false, status: 403 });
  });

  it.each([null, ""])("checkRoute returns 400 for a missing __path (%s)", (path) => {
    expect(checkRoute("GET", path)).toMatchObject({ ok: false, status: 400 });
  });

  it.each(["appointments/../x", "appointments/../users", "appointments%2F1", "openapi.json", "agent/chat"])(
    "returns 403 through the handler for __path=%s",
    async (path) => {
      const { deps, calls } = makeDeps();
      const res = await handleProviderProxy(req(path), ENV, deps);
      expect(res.status).toBe(403);
      expect(calls).toHaveLength(0);
    }
  );

  it("returns 400 when __path is missing", async () => {
    const { deps, calls } = makeDeps();
    const res = await handleProviderProxy(rawReq(`${ENDPOINT}?limit=1000`), ENV, deps);
    expect(res.status).toBe(400);
    expect(calls).toHaveLength(0);
  });

  it("refuses PATCH on a collection", () => {
    expect(checkRoute("PATCH", "appointments")).toMatchObject({ ok: false, status: 403 });
  });

  it("normalises allowed paths", () => {
    expect(checkRoute("GET", "appointments")).toEqual({
      ok: true,
      upstreamPath: "/appointments/",
    });
    expect(checkRoute("GET", "/appointments/")).toEqual({
      ok: true,
      upstreamPath: "/appointments/",
    });
    expect(checkRoute("GET", "appointments/42")).toEqual({
      ok: true,
      upstreamPath: "/appointments/42",
    });
    expect(checkRoute("PATCH", "/appointments/42")).toEqual({
      ok: true,
      upstreamPath: "/appointments/42",
    });
  });
});

describe("forwarding", () => {
  it("forwards the query string and sets X-Internal-Key", async () => {
    const { deps, calls } = makeDeps();
    await handleProviderProxy(req("/services?provider_id=3&limit=1000"), ENV, deps);
    const [url, init] = calls[0];
    expect(url).toBe("https://backend.test/services/?provider_id=3&limit=1000");
    expect(init.method).toBe("GET");
    const headers = new Headers(init.headers);
    expect(headers.get("x-internal-key")).toBe(ENV.INTERNAL_API_KEY);
    expect(headers.get("content-type")).toBe("application/json");
  });

  it("does not forward client headers, cookies or the passcode", async () => {
    const { deps, calls } = makeDeps();
    await handleProviderProxy(
      req("/appointments?limit=5", {
        headers: {
          Cookie: "session=abc",
          Authorization: "Bearer xyz",
          "X-Forwarded-For": "1.2.3.4",
          "X-Internal-Key": "client-supplied",
        },
      }),
      ENV,
      deps
    );
    const headers = new Headers(calls[0][1].headers);
    const names = [...headers.keys()].sort();
    expect(names).toEqual(["accept", "content-type", "x-internal-key"]);
    expect(headers.get("x-internal-key")).toBe(ENV.INTERNAL_API_KEY);
    expect(JSON.stringify([...headers.entries()])).not.toContain(ENV.PROVIDER_PIN);
  });

  it("forwards PATCH __path=appointments/3 with method, JSON body and X-Internal-Key", async () => {
    const { deps, calls } = makeDeps(() => jsonResponse(200, { id: 3, status: "cancelled" }));
    const res = await handleProviderProxy(
      rawReq(`${ENDPOINT}?__path=appointments/3`, {
        method: "PATCH",
        body: JSON.stringify({ status: "cancelled" }),
      }),
      ENV,
      deps
    );
    expect(res.status).toBe(200);
    const [url, init] = calls[0];
    expect(url).toBe("https://backend.test/appointments/3");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body as string)).toEqual({ status: "cancelled" });
    expect(new Headers(init.headers).get("x-internal-key")).toBe(ENV.INTERNAL_API_KEY);
  });

  it("forwards GET __path=appointments&limit=1000 without __path", async () => {
    const { deps, calls } = makeDeps();
    const res = await handleProviderProxy(
      rawReq(`${ENDPOINT}?__path=appointments&limit=1000`),
      ENV,
      deps
    );
    expect(res.status).toBe(200);
    const [url, init] = calls[0];
    expect(url).toBe("https://backend.test/appointments/?limit=1000");
    expect(url).not.toContain("__path");
    expect(init.method).toBe("GET");
  });

  it("forwards no query string when __path is the only parameter", async () => {
    const { deps, calls } = makeDeps();
    await handleProviderProxy(rawReq(`${ENDPOINT}?__path=providers`), ENV, deps);
    expect(calls[0][0]).toBe("https://backend.test/providers/");
  });

  it("forwards a PATCH body", async () => {
    const { deps, calls } = makeDeps(() => jsonResponse(200, { id: 7, status: "confirmed" }));
    const res = await handleProviderProxy(
      req("/appointments/7", { method: "PATCH", body: JSON.stringify({ status: "confirmed" }) }),
      ENV,
      deps
    );
    expect(res.status).toBe(200);
    expect(await bodyOf(res)).toEqual({ id: 7, status: "confirmed" });
    const [url, init] = calls[0];
    expect(url).toBe("https://backend.test/appointments/7");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body as string)).toEqual({ status: "confirmed" });
  });

  it("returns 413 for a body over 10 KB", async () => {
    const { deps, calls } = makeDeps();
    const big = JSON.stringify({ status: "x".repeat(MAX_BODY_BYTES) });
    const res = await handleProviderProxy(
      req("/appointments/7", { method: "PATCH", body: big }),
      ENV,
      deps
    );
    expect(res.status).toBe(413);
    expect(calls).toHaveLength(0);
  });

  it("passes an upstream error status through", async () => {
    const { deps } = makeDeps(() => jsonResponse(404, { detail: "Appointment not found" }));
    const res = await handleProviderProxy(req("/appointments/999"), ENV, deps);
    expect(res.status).toBe(404);
    expect(await bodyOf(res)).toEqual({ detail: "Appointment not found" });
  });

  it("returns 502 when the backend is unreachable", async () => {
    const { deps } = makeDeps(() => {
      throw new TypeError("fetch failed");
    });
    const res = await handleProviderProxy(req("/providers"), ENV, deps);
    expect(res.status).toBe(502);
    expect(await bodyOf(res)).toEqual({ detail: WAKING_UP_DETAIL });
  });

  it("times out a slow backend with 502", async () => {
    const { deps } = makeDeps();
    deps.fetch = ((_url: string, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(init.signal?.reason));
      })) as unknown as typeof fetch;
    const res = await handleProviderProxy(req("/providers"), ENV, { ...deps, timeoutMs: 20 });
    expect(res.status).toBe(502);
  });
});

describe("configuration", () => {
  it.each(["PROVIDER_PIN", "BACKEND_URL", "INTERNAL_API_KEY"] as const)(
    "returns 500 when %s is missing",
    async (name) => {
      const { deps, calls } = makeDeps();
      const res = await handleProviderProxy(req("/providers"), { ...ENV, [name]: undefined }, deps);
      expect(res.status).toBe(500);
      expect(await bodyOf(res)).toEqual({ detail: "Proxy is not configured" });
      expect(calls).toHaveLength(0);
    }
  );
});

describe("secrets never reach the client", () => {
  const cases: Array<[string, () => Request, () => Response]> = [
    ["success", () => req("/providers"), () => jsonResponse(200, [{ id: 1 }])],
    ["wrong pin", () => req("/providers", { pin: "bad" }), () => jsonResponse(200, [])],
    ["forbidden", () => req("/openapi.json"), () => jsonResponse(200, [])],
    ["upstream error", () => req("/users"), () => jsonResponse(500, { detail: "boom" })],
    [
      "upstream echoes the key",
      () => req("/users"),
      () => jsonResponse(200, { leaked: ENV.INTERNAL_API_KEY }),
    ],
  ];

  it.each(cases)("%s: response never contains the key", async (_name, makeReq, upstream) => {
    const { deps } = makeDeps(upstream);
    const res = await handleProviderProxy(makeReq(), ENV, deps);
    const text = await res.text();
    const headerText = JSON.stringify([...res.headers.entries()]);
    expect(text).not.toContain(ENV.INTERNAL_API_KEY);
    expect(headerText).not.toContain(ENV.INTERNAL_API_KEY);
  });
});
