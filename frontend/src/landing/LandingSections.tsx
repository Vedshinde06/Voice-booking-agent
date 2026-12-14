/**
 * The two landing sections under the hero:
 *
 * - "How a call goes" (white): five steps. One column on a phone (number and
 *   label on one row, sentence below), two columns from md with the last step
 *   spanning both, and five columns with a thin connector line from xl.
 *   Step 5, doctor approval, is emphasised with a soft green fill and an
 *   accent border.
 * - "Built to be safe" (band background): four guardrail cards with a shield
 *   icon, 2x2 from md.
 *
 * Text lives in landingContent.ts. Card borders use line-strong so they stay
 * visible on both section backgrounds.
 */
import {
  CALL_FLOW,
  CALL_FLOW_HEADING,
  GUARDRAILS,
  SAFETY_HEADING,
  SAFETY_INTRO,
} from "./landingContent";

/** Small decorative shield with a check mark, drawn inline (no icon library). */
function ShieldCheckIcon({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.2 7.5 9.5 4.3-1.3 7.5-4.9 7.5-9.5V6L12 3Z" />
      <path d="m8.75 12 2.25 2.25 4.25-4.5" />
    </svg>
  );
}

export function HowACallGoes() {
  const last = CALL_FLOW.length - 1;
  return (
    <section className="border-t border-line bg-surface" aria-labelledby="call-flow-heading">
      <div className="max-w-6xl mx-auto px-4 py-12 md:px-8 md:py-16">
        <h2 id="call-flow-heading" className="font-serif text-2xl font-semibold text-ink md:text-3xl">
          {CALL_FLOW_HEADING}
        </h2>
        <ol className="mt-6 grid grid-cols-1 gap-3 md:mt-8 md:grid-cols-2 md:gap-4 xl:grid-cols-5">
          {CALL_FLOW.map((step, i) => (
            <li
              key={step.label}
              data-emphasis={step.emphasis ? "true" : undefined}
              className={`relative rounded-xl border p-4 ${
                step.emphasis
                  ? "border-accent bg-accent-soft md:col-span-2 xl:col-span-1"
                  : "border-line-strong bg-muted"
              } ${i < last ? "xl:after:absolute xl:after:left-full xl:after:top-8 xl:after:h-px xl:after:w-4 xl:after:bg-line-strong" : ""}`}
            >
              <div className="flex items-center gap-3 xl:items-start">
                <span
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold tabular-nums ${
                    step.emphasis ? "bg-accent text-white" : "bg-accent-soft text-accent-hover"
                  }`}
                  aria-hidden="true"
                >
                  {i + 1}
                </span>
                <h3 className="font-serif text-lg font-semibold leading-snug text-ink xl:pt-0.5">
                  {step.label}
                </h3>
              </div>
              <p className={`mt-2 text-base ${step.emphasis ? "text-ink" : "text-ink-soft"}`}>
                {step.text}
              </p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

export function BuiltToBeSafe() {
  return (
    <section className="border-t border-line bg-band" aria-labelledby="safety-heading">
      <div className="max-w-6xl mx-auto px-4 py-12 md:px-8 md:py-16">
        <h2 id="safety-heading" className="font-serif text-2xl font-semibold text-ink md:text-3xl">
          {SAFETY_HEADING}
        </h2>
        <p className="mt-3 max-w-3xl text-base text-ink-soft md:text-lg">{SAFETY_INTRO}</p>
        <ul className="mt-6 grid grid-cols-1 gap-3 md:mt-8 md:grid-cols-2 md:gap-4">
          {GUARDRAILS.map((item) => (
            <li
              key={item.title}
              className="flex gap-3 rounded-xl border border-line-strong bg-surface p-4"
            >
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent-hover">
                <ShieldCheckIcon />
              </span>
              <div className="min-w-0">
                <h3 className="font-serif text-lg font-semibold leading-snug text-ink">{item.title}</h3>
                <p className="mt-1 text-base text-ink-soft">{item.text}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
