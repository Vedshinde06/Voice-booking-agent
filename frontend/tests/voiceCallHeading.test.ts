import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  headingIsLiveRegion,
  voiceCallHeading,
  type VoiceConnectionState,
} from "../src/components/voiceCallHeading.js";

const heading = (connection: VoiceConnectionState, agentPresent = true, error = "") =>
  voiceCallHeading({ connection, agentPresent, error });

describe("Voice tab heading", () => {
  it("is a neutral 'On the call' while live with the assistant", () => {
    expect(heading("live")).toEqual({
      title: "On the call",
      sub: "Speak naturally. The assistant will guide you through the booking.",
    });
  });

  it("never says who is talking while live", () => {
    const { title } = heading("live");
    expect(title).not.toMatch(/listening|speaking|thinking/i);
  });

  it("still says it is waiting before the assistant joins", () => {
    expect(heading("live", false).title).toBe("Waiting for the assistant");
  });

  it("keeps the texts before and after the call", () => {
    expect(heading("idle")).toEqual({
      title: "Ready to call",
      sub: "Your browser will ask to use your microphone.",
    });
    expect(heading("permission").title).toBe("Allow microphone access");
    expect(heading("token").title).toBe("Connecting");
    expect(heading("connecting")).toEqual({ title: "Connecting", sub: "Setting up a private room." });
    expect(heading("ending")).toEqual({ title: "Ending call", sub: "Please wait." });
    expect(heading("error", false, "Mic blocked.")).toEqual({
      title: "Couldn't start the call",
      sub: "Mic blocked.",
    });
  });
});

describe("live regions", () => {
  it("the heading is a live region only outside a live call", () => {
    expect(headingIsLiveRegion("live")).toBe(false);
    for (const c of ["idle", "permission", "token", "connecting", "ending", "error"] as const) {
      expect(headingIsLiveRegion(c)).toBe(true);
    }
  });

  it("VoiceCall has one fixed polite region (the status line) and a conditional heading", () => {
    const here = dirname(fileURLToPath(import.meta.url));
    const source = readFileSync(resolve(here, "../src/components/VoiceCall.tsx"), "utf8");
    expect(source.match(/aria-live="polite"/g)).toHaveLength(1);
    expect(source).toContain(`aria-live={headingIsLiveRegion(connection) ? 'polite' : 'off'}`);
    expect(source).not.toContain("Assistant is speaking");
  });
});
