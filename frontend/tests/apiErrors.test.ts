import { describe, expect, it } from "vitest";

import {
  ApiError,
  BUSY_MESSAGE,
  NEUTRAL_ERROR_MESSAGE,
  apiErrorFromResponse,
  describeFailure,
  extractDetail,
  isLimitResponse,
  isSafeMessage,
} from "../src/lib/apiErrors.js";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("limit detection: shows the limit card (daily caps only)", () => {
  it("isLimitResponse matches only the daily cap wording", () => {
    expect(isLimitResponse("The daily demo limit has been reached. Please try again tomorrow.")).toBe(true);
    expect(isLimitResponse("The daily voice demo limit has been reached. Please try again tomorrow.")).toBe(true);
    expect(isLimitResponse("Too many requests. Please slow down.")).toBe(false);
    expect(isLimitResponse("This conversation reached its length limit. Please start a new one.")).toBe(false);
    expect(isLimitResponse(null)).toBe(false);
  });

  it("the backend's daily chat cap response", async () => {
    const err = await apiErrorFromResponse(
      jsonResponse(429, { detail: "The daily demo limit has been reached. Please try again tomorrow." })
    );
    expect(describeFailure(err)).toEqual({ kind: "limit" });
  });

  it("the backend's daily voice session cap response", async () => {
    const err = await apiErrorFromResponse(
      jsonResponse(429, { detail: "The daily voice demo limit has been reached. Please try again tomorrow." })
    );
    expect(describeFailure(err)).toEqual({ kind: "limit" });
  });

  it("the daily-limit detail even if a proxy changed the status", () => {
    const err = new ApiError(503, "The daily demo limit has been reached. Please try again tomorrow.");
    expect(describeFailure(err)).toEqual({ kind: "limit" });
  });

});

describe("other 429s: neutral notice, not the limit card", () => {
  it("the per-session length cap keeps its plain sentence", async () => {
    const detail = "This conversation reached its length limit. Please start a new one.";
    const err = await apiErrorFromResponse(jsonResponse(429, { detail }));
    expect(describeFailure(err)).toEqual({ kind: "notice", message: detail });
  });

  it("the per-IP throttle keeps its plain sentence", async () => {
    const detail = "Too many requests. Please slow down.";
    const err = await apiErrorFromResponse(jsonResponse(429, { detail }));
    expect(describeFailure(err)).toEqual({ kind: "notice", message: detail });
  });

  it("a 429 with a non-JSON or unsafe body shows the busy message", async () => {
    const err = await apiErrorFromResponse(new Response("rate limited", { status: 429 }));
    expect(describeFailure(err)).toEqual({ kind: "notice", message: BUSY_MESSAGE });
    expect(describeFailure(new ApiError(429, '{"error":"x"}'))).toEqual({
      kind: "notice",
      message: BUSY_MESSAGE,
    });
  });
});

describe("other errors: normal error message", () => {
  it("503 with a plain backend sentence keeps that sentence", async () => {
    const detail = "The booking service is temporarily unavailable. Please try again in a moment.";
    const err = await apiErrorFromResponse(jsonResponse(503, { detail }));
    expect(describeFailure(err)).toEqual({ kind: "error", message: detail });
  });

  it("422 validation errors use the first msg", async () => {
    const err = await apiErrorFromResponse(
      jsonResponse(422, { detail: [{ loc: ["body", "message"], msg: "Field required" }] })
    );
    expect(describeFailure(err)).toEqual({ kind: "error", message: "Field required" });
  });

  it("500 with an HTML body shows the neutral message", async () => {
    const err = await apiErrorFromResponse(
      new Response("<html><body>Internal Server Error</body></html>", { status: 500 })
    );
    expect(describeFailure(err)).toEqual({ kind: "error", message: NEUTRAL_ERROR_MESSAGE });
  });

  it("a detail holding JSON or a stack trace shows the neutral message", () => {
    expect(describeFailure(new ApiError(500, '{"error":"boom"}'))).toEqual({
      kind: "error",
      message: NEUTRAL_ERROR_MESSAGE,
    });
    expect(
      describeFailure(new ApiError(500, "Traceback (most recent call last):\n  File x.py"))
    ).toEqual({ kind: "error", message: NEUTRAL_ERROR_MESSAGE });
  });

  it("network failure (fetch TypeError) shows the neutral message", () => {
    expect(describeFailure(new TypeError("Failed to fetch"))).toEqual({
      kind: "error",
      message: NEUTRAL_ERROR_MESSAGE,
    });
  });

  it("unknown thrown values show the neutral message", () => {
    expect(describeFailure("oops")).toEqual({ kind: "error", message: NEUTRAL_ERROR_MESSAGE });
    expect(describeFailure(undefined)).toEqual({ kind: "error", message: NEUTRAL_ERROR_MESSAGE });
  });

  it("non-429 errors without limit wording are plain errors", () => {
    expect(describeFailure(new ApiError(503, "Unable to issue a LiveKit session token."))).toEqual({
      kind: "error",
      message: "Unable to issue a LiveKit session token.",
    });
    expect(describeFailure(new ApiError(500, null))).toEqual({
      kind: "error",
      message: NEUTRAL_ERROR_MESSAGE,
    });
  });
});

describe("helpers", () => {
  it("extractDetail ignores unreadable bodies", () => {
    expect(extractDetail(null)).toBeNull();
    expect(extractDetail("text")).toBeNull();
    expect(extractDetail({ detail: { code: "X" } })).toBeNull();
    expect(extractDetail({ detail: [] })).toBeNull();
  });

  it("isSafeMessage rejects empty and very long text", () => {
    expect(isSafeMessage("")).toBe(false);
    expect(isSafeMessage("   ")).toBe(false);
    expect(isSafeMessage("a".repeat(201))).toBe(false);
    expect(isSafeMessage("Please try again.")).toBe(true);
  });
});
