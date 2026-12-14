/**
 * "Example call" card for the landing hero, styled as a voice call rather
 * than a chat: a header with a call timer, a decorative waveform with a
 * status chip (Listening / Thinking / Speaking), and the lines below as live
 * captions. The captions play through once in step with the chip; the line
 * being spoken is full strength and earlier lines are muted.
 *
 * Every line is in the DOM from the start (future lines are transparent), so
 * the card never changes height and screen readers get the whole transcript.
 * With prefers-reduced-motion, or when rendered outside a browser, all lines
 * show at once, the bars are static and the chip does not cycle. The chip is
 * plain text, not a live region.
 */
import { useEffect, useState } from "react";

import {
  CALL_TIMER,
  EXAMPLE_CALL,
  FINAL_STATUS,
  callTimeline,
  lineState,
  type CallStatus,
} from "./landingContent";
import { PhoneIcon } from "./PhoneIcon";

const STEPS = callTimeline();
const LAST_LINE = EXAMPLE_CALL.length - 1;

/** Bar heights in px for the waveform: a fixed, uneven pattern. */
const BAR_HEIGHTS = Array.from({ length: 24 }, (_, i) =>
  Math.round(8 + 18 * Math.abs(Math.sin(i * 1.7 + 0.4))),
);

function shouldAnimate(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function ExampleCall() {
  const [animate] = useState(shouldAnimate);
  const [stepIndex, setStepIndex] = useState(0);

  useEffect(() => {
    if (!animate || stepIndex >= STEPS.length) return;
    const timer = window.setTimeout(() => setStepIndex((i) => i + 1), STEPS[stepIndex].ms);
    return () => window.clearTimeout(timer);
  }, [animate, stepIndex]);

  const step = animate ? (STEPS[stepIndex] ?? { line: LAST_LINE, status: FINAL_STATUS }) : null;
  const status: CallStatus = step ? step.status : FINAL_STATUS;

  return (
    <figure className="min-w-0 rounded-xl border border-line bg-surface p-4 shadow-sm sm:p-5">
      <figcaption className="flex items-center justify-between gap-3">
        <span className="flex items-center gap-2 text-[15px] font-medium text-ink">
          <span className="h-2 w-2 rounded-full bg-accent" aria-hidden="true" />
          Example call
        </span>
        <span className="flex items-center gap-1.5 text-[15px] text-ink-soft tabular-nums">
          <PhoneIcon className="h-4 w-4 text-accent" />
          <span className="sr-only">Call length </span>
          {CALL_TIMER}
        </span>
      </figcaption>

      <div className="mt-3 flex items-center gap-3 rounded-xl bg-muted px-3 py-2">
        <div
          className="call-wave flex h-8 min-w-0 max-w-[240px] flex-1 items-center justify-between gap-[2px] overflow-hidden"
          data-status={status}
          aria-hidden="true"
        >
          {BAR_HEIGHTS.map((height, i) => (
            <span
              key={i}
              className="animate-wave w-[3px] shrink-0 rounded-full bg-accent"
              style={{
                height,
                animationDuration: `${0.9 + (i % 5) * 0.15}s`,
                animationDelay: `${-(i * 0.13).toFixed(2)}s`,
              }}
            />
          ))}
        </div>
        <span className="ml-auto w-24 shrink-0 rounded-xl bg-accent-soft px-2 py-1 text-center text-[13px] font-semibold text-accent-hover">
          {status}
        </span>
      </div>

      <ol className="mt-3 flex flex-col gap-2">
        {EXAMPLE_CALL.map((line, i) => {
          const state = lineState(i, step);
          const strong = state === "current" || state === "shown";
          return (
            <li
              key={i}
              data-state={state}
              className={`grid grid-cols-[4rem_minmax(0,1fr)] items-baseline gap-x-3 transition-[opacity,color] duration-500 motion-reduce:transition-none ${
                state === "future" ? "opacity-0" : "opacity-100"
              }`}
            >
              <span
                className={`text-xs font-semibold uppercase tracking-wider ${strong ? "text-accent-hover" : "text-ink-soft"}`}
              >
                {line.speaker}
              </span>
              <p className={`text-[15px] leading-snug break-words ${strong ? "text-ink" : "text-ink-soft"}`}>
                {line.text}
              </p>
            </li>
          );
        })}
      </ol>
    </figure>
  );
}
