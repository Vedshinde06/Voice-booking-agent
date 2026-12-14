import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  CALLER_STOP_DEBOUNCE_MS,
  PENDING_TURN_MAX_MS,
  createVoiceStatusTracker,
  deriveVoiceStatus,
  parseAgentState,
  voiceStatusLabel,
  type AgentState,
  type VoiceStatus,
} from "../src/lib/voiceStatus.js";

const AGENT_STATES: AgentState[] = ["initializing", "idle", "listening", "thinking", "speaking"];

describe("state to label mapping", () => {
  it("maps each status to its label", () => {
    expect(voiceStatusLabel("listening")).toBe("Listening");
    expect(voiceStatusLabel("thinking")).toBe("Got it, thinking...");
    expect(voiceStatusLabel("speaking")).toBe("Speaking");
    expect(voiceStatusLabel(null)).toBe("");
  });

  it("maps agent states", () => {
    const at = (agentState: AgentState) =>
      deriveVoiceStatus({ agentState, callerSpeaking: false, turnPending: false });
    expect(at("initializing")).toBe("listening");
    expect(at("idle")).toBe("listening");
    expect(at("listening")).toBe("listening");
    expect(at("thinking")).toBe("thinking");
    expect(at("speaking")).toBe("speaking");
  });

  it("shows Listening while the caller speaks", () => {
    expect(
      deriveVoiceStatus({ agentState: "listening", callerSpeaking: true, turnPending: false }),
    ).toBe("listening");
  });

  it("parses only known attribute values", () => {
    for (const s of AGENT_STATES) expect(parseAgentState(s)).toBe(s);
    expect(parseAgentState(undefined)).toBeNull();
    expect(parseAgentState(null)).toBeNull();
    expect(parseAgentState("")).toBeNull();
    expect(parseAgentState("dreaming")).toBeNull();
  });
});

describe("unavailable agent state", () => {
  it("shows nothing whatever the mic does", () => {
    for (const callerSpeaking of [true, false]) {
      for (const turnPending of [true, false]) {
        expect(deriveVoiceStatus({ agentState: null, callerSpeaking, turnPending })).toBeNull();
      }
    }
  });

  it("the tracker never starts a pending turn without an agent state", () => {
    vi.useFakeTimers();
    const seen: (VoiceStatus | null)[] = [];
    const t = createVoiceStatusTracker((s) => seen.push(s));
    t.setAgentState(null);
    t.setCallerSpeaking(true);
    t.setCallerSpeaking(false);
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS * 3);
    expect(t.getStatus()).toBeNull();
    expect(seen).toEqual([null]);
    t.dispose();
    vi.useRealTimers();
  });
});

describe("never thinking while the agent speaks", () => {
  it("speaking wins over every other input", () => {
    for (const callerSpeaking of [true, false]) {
      for (const turnPending of [true, false]) {
        expect(
          deriveVoiceStatus({ agentState: "speaking", callerSpeaking, turnPending }),
        ).toBe("speaking");
      }
    }
  });
});

describe("tracker: end-of-turn wait and debounce", () => {
  let seen: (VoiceStatus | null)[];
  let tracker: ReturnType<typeof createVoiceStatusTracker>;

  beforeEach(() => {
    vi.useFakeTimers();
    seen = [];
    tracker = createVoiceStatusTracker((s) => seen.push(s));
    tracker.setAgentState("listening");
  });

  afterEach(() => {
    tracker.dispose();
    vi.useRealTimers();
  });

  it("shows thinking 400 ms after the caller stops, until the agent speaks", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS - 1);
    expect(tracker.getStatus()).toBe("listening");
    vi.advanceTimersByTime(1);
    expect(tracker.getStatus()).toBe("thinking");

    tracker.setAgentState("thinking");
    expect(tracker.getStatus()).toBe("thinking");
    tracker.setAgentState("speaking");
    expect(tracker.getStatus()).toBe("speaking");
    tracker.setAgentState("listening");
    expect(tracker.getStatus()).toBe("listening");
    expect(seen).toEqual(["listening", "thinking", "speaking", "listening"]);
  });

  it("does not flicker when the caller pauses mid-sentence", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    vi.advanceTimersByTime(300);
    tracker.setCallerSpeaking(true);
    vi.advanceTimersByTime(300);
    tracker.setCallerSpeaking(false);
    vi.advanceTimersByTime(399);
    expect(seen).toEqual(["listening"]); // never left Listening
    vi.advanceTimersByTime(1);
    expect(seen).toEqual(["listening", "thinking"]);
  });

  it("shows the agent's thinking state right away, no debounce", () => {
    tracker.setAgentState("thinking");
    expect(tracker.getStatus()).toBe("thinking");
  });

  it("speaking cancels a pending debounce and never shows thinking", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    tracker.setAgentState("speaking");
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS * 5);
    expect(seen).toEqual(["listening", "speaking"]);
  });

  it("the caller stopping while the agent speaks does not start thinking", () => {
    tracker.setAgentState("speaking");
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS * 5);
    expect(tracker.getStatus()).toBe("speaking");
    expect(seen).not.toContain("thinking");
  });

  it("the caller speaking again returns to Listening", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS);
    expect(tracker.getStatus()).toBe("thinking");
    tracker.setCallerSpeaking(true);
    expect(tracker.getStatus()).toBe("listening");
  });

  it("agent thinking then back to listening without speaking clears thinking", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS);
    tracker.setAgentState("thinking");
    tracker.setAgentState("listening");
    expect(tracker.getStatus()).toBe("listening");
  });

  it("a noise that never becomes a turn stops showing thinking after the cap", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS);
    expect(tracker.getStatus()).toBe("thinking");
    vi.advanceTimersByTime(PENDING_TURN_MAX_MS);
    expect(tracker.getStatus()).toBe("listening");
  });

  it("the agent leaving shows nothing and cancels timers", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    tracker.setAgentState(null);
    vi.advanceTimersByTime(CALLER_STOP_DEBOUNCE_MS * 5);
    expect(tracker.getStatus()).toBeNull();
    expect(seen).toEqual(["listening", null]);
  });

  it("dispose stops all further updates", () => {
    tracker.setCallerSpeaking(true);
    tracker.setCallerSpeaking(false);
    tracker.dispose();
    vi.advanceTimersByTime(PENDING_TURN_MAX_MS * 2);
    expect(seen).toEqual(["listening"]);
  });
});
