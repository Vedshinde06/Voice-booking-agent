/**
 * Text and links for the landing hero, including the scripted "Example call"
 * and its timeline. Plain data with no imports, so Node tests can check the exact
 * wording without compiling JSX.
 */
export const REPO_URL = "https://github.com/Vedshinde06/Voice-booking-agent";
export const DEMO_HINT = "Demo clinic: try booking a physiotherapy visit for tomorrow morning.";

export type Speaker = "Agent" | "Caller";

export interface CallLine {
  speaker: Speaker;
  text: string;
}

export const EXAMPLE_CALL: readonly CallLine[] = [
  { speaker: "Agent", text: "Hi! I can help you book an appointment. May I have your name and phone number?" },
  { speaker: "Caller", text: "Sam, 98765 43210." },
  { speaker: "Agent", text: "Which doctor would you like to see: Physiotherapy, Dentist or Skin Specialist?" },
  { speaker: "Caller", text: "Physiotherapy, tomorrow morning." },
  { speaker: "Agent", text: "The open times are 10:30 AM, 11:00 AM or 12:30 PM. Which one works for you?" },
  { speaker: "Caller", text: "10:30." },
  { speaker: "Agent", text: "You're booked with Dr. Priya Shah for tomorrow at 10:30 AM." },
];

export const HERO_SUPPORT = "answers the call, books the visit and holds it until the doctor approves.";
export const HERO_SECOND_LINE = "Talk to it in your browser, or use text chat.";
export const HERO_BADGE = "Voice-first";
export const PRIMARY_CTA = "Start a demo call";
export const CTA_NOTE = "Uses your microphone. No signup.";
/** Static call timer shown in the example call card. */
export const CALL_TIMER = "0:42";

export type CallStatus = "Listening" | "Thinking" | "Speaking";

/** One beat of the example call: which line is being spoken and the status chip. */
export interface CallStep {
  line: number;
  status: CallStatus;
  ms: number;
}

/** How long each kind of beat lasts, in milliseconds. */
export const STEP_MS: Record<CallStatus, number> = {
  Speaking: 1900,
  Listening: 1300,
  Thinking: 700,
};

/** Status once the call has played through, and with reduced motion. */
export const FINAL_STATUS: CallStatus = "Listening";

/**
 * The example call as beats: the agent's lines are "Speaking", the caller's
 * lines are "Listening", and the agent is "Thinking" after each caller line.
 */
export function callTimeline(lines: readonly CallLine[] = EXAMPLE_CALL): CallStep[] {
  const steps: CallStep[] = [];
  lines.forEach((line, i) => {
    if (line.speaker === "Agent") {
      steps.push({ line: i, status: "Speaking", ms: STEP_MS.Speaking });
      return;
    }
    steps.push({ line: i, status: "Listening", ms: STEP_MS.Listening });
    if (i < lines.length - 1) steps.push({ line: i, status: "Thinking", ms: STEP_MS.Thinking });
  });
  return steps;
}

/**
 * How a caption shows at a given beat: the spoken line is "current", earlier
 * lines are "past" (muted), later ones "future" (hidden). With no beat
 * (reduced motion, or no browser) every line is "shown" at full strength.
 */
export type LineState = "past" | "current" | "future" | "shown";

export function lineState(index: number, step: Pick<CallStep, "line"> | null): LineState {
  if (!step) return "shown";
  if (index < step.line) return "past";
  return index === step.line ? "current" : "future";
}

/** "How a call goes": the five steps of a call, ending with doctor approval. */
export interface CallFlowStep {
  label: string;
  text: string;
  /** Visibly emphasised: doctor approval is what sets the product apart. */
  emphasis?: boolean;
}

export const CALL_FLOW_HEADING = "How a call goes";

export const CALL_FLOW: readonly CallFlowStep[] = [
  {
    label: "Greets and takes your details",
    text: "The assistant asks for your name and phone number and reads them back to confirm.",
  },
  {
    label: "Picks a doctor",
    text: "Choose by name, by specialty, or just say “the first one”.",
  },
  {
    label: "Finds a time",
    text: "It offers real open slots for the day you ask for, such as tomorrow or a date.",
  },
  {
    label: "Confirms with you",
    text: "It repeats the booking and only books after you say yes.",
  },
  {
    label: "Doctor approves",
    text: "The request lands in the provider portal. Nothing is final until the doctor approves.",
    emphasis: true,
  },
];

/** "Built to be safe": hard limits enforced in code. */
export interface Guardrail {
  title: string;
  text: string;
}

export const SAFETY_HEADING = "Built to be safe";
export const SAFETY_INTRO =
  "A voice agent that books real appointments needs hard limits. These are enforced in code, not left to the model.";

export const GUARDRAILS: readonly Guardrail[] = [
  {
    title: "No booking without a clear yes",
    text: "The booking step only runs after the caller explicitly agrees to the recap.",
  },
  {
    title: "No changes over the phone",
    text: "After booking, the assistant cannot change or cancel it and never claims to. It points you to the clinic.",
  },
  {
    title: "Numbers checked in code",
    text: "Phone numbers are extracted and validated by code, so a misheard digit triggers a re-ask, not a wrong booking.",
  },
  {
    title: "A doctor in the loop",
    text: "Every booking waits for provider approval in the portal.",
  },
];

/*
 * "Under the hood". Every claim here was checked against the repo:
 * - five tools: app/tools/booking_tools.py TOOLS
 * - fixed replies: app/agents/graph.py _fixed_voice_reply (voice calls only;
 *   it falls back to the model when data is missing)
 * - per-session lock: app/agents/session_lock.py (fails open after a timeout,
 *   so the overlap guarantee comes from app/crud/appointments.py, which locks
 *   and rejects overlapping appointments for a doctor)
 * - "One moment": voice/agent.py FILLER_TEXT; status line: src/lib/voiceStatus.ts
 * - 800+ tests: 567 backend + 151 voice + frontend, by pytest/vitest collection
 */
export const HOOD_HEADING = "Under the hood";
export const HOOD_INTRO =
  "Real components, deployed and tested. This is how a call flows through the system.";

export interface ArchitectureNode {
  title: string;
  detail: string;
}

/** Left to right (top to bottom on a phone): the path of a call. */
export const ARCHITECTURE: readonly ArchitectureNode[] = [
  { title: "Caller", detail: "In the browser, over WebRTC" },
  { title: "Voice worker", detail: "Speech-to-text and text-to-speech on LiveKit" },
  { title: "Agent API", detail: "FastAPI + LangGraph, five tools" },
  { title: "Postgres", detail: "Bookings and doctors" },
  { title: "Provider portal", detail: "Doctors approve bookings through the API" },
];

/** Screen-reader text for the diagram, which is hidden from assistive tech. */
export const ARCHITECTURE_DESCRIPTION =
  "How a call flows: the caller talks in the browser over WebRTC to the voice worker, " +
  "which turns speech into text and replies back into speech using LiveKit. " +
  "The voice worker sends each turn to the agent API, built with FastAPI and LangGraph and five tools, " +
  "which stores bookings in Postgres. Doctors then approve bookings in the provider portal, through the same API.";

export const STACK_HEADING = "Built with";
export const STACK: readonly string[] = [
  "LiveKit",
  "FastAPI",
  "LangGraph",
  "Postgres (Neon)",
  "React + Vite",
  "Render",
  "Vercel",
];

export const DECISIONS_HEADING = "Engineering decisions";

export interface Decision {
  title: string;
  text: string;
}

export const DECISIONS: readonly Decision[] = [
  {
    title: "Fixed replies in code",
    text:
      "In voice calls, predictable steps such as the details read-back, the doctor list, the slot offer " +
      "and the booking recap are written by code. The model is not called for those replies, so they are faster and cannot drift.",
  },
  {
    title: "One turn at a time",
    text:
      "A per-session lock runs a call's turns one after another, so a caller who speaks over a reply does not start a second turn on top of it. " +
      "The database also refuses overlapping appointments for the same doctor.",
  },
  {
    title: "Never silent",
    text:
      "If the backend is slow, the assistant says “One moment” on its own, " +
      "and the page shows when it is listening, thinking or speaking.",
  },
];

export const PROOF_LINE = "800+ automated tests across the backend, the voice worker and the frontend.";

/* Footer */
export const FOOTER_BYLINE = "Built by Vedant Shinde, final-year AI and Data Science student.";
export const FOOTER_NOTE = "Demo clinic with sample doctors. No real patient data.";

export interface FooterLink {
  label: string;
  href: string;
}

/** Provider portal first: it is the first link on a phone too. */
export const FOOTER_LINKS: readonly FooterLink[] = [
  { label: "Provider portal", href: "#/provider" },
  { label: "Source", href: REPO_URL },
  { label: "GitHub", href: "https://github.com/Vedshinde06" },
  { label: "LinkedIn", href: "https://www.linkedin.com/in/vedant-shinde-66531a346" },
  { label: "Email", href: "mailto:vedantshinde501@gmail.com" },
];
