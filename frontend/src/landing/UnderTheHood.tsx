/**
 * "Under the hood" (white, under the band of "Built to be safe"): an
 * architecture diagram of how a call flows, the stack as text chips, three
 * engineering decisions and one proof line.
 *
 * The diagram is HTML/CSS with inline SVG arrows: a column on phones and
 * tablets, a row from lg. It is aria-hidden; screen readers get the
 * visually hidden ARCHITECTURE_DESCRIPTION instead. Text lives in
 * landingContent.ts.
 */
import {
  ARCHITECTURE,
  ARCHITECTURE_DESCRIPTION,
  DECISIONS,
  DECISIONS_HEADING,
  HOOD_HEADING,
  HOOD_INTRO,
  PROOF_LINE,
  STACK,
  STACK_HEADING,
} from "./landingContent";

/** Thin arrow between two diagram boxes: down on small screens, right from lg. */
function Arrow() {
  const line = { stroke: "currentColor", strokeWidth: 1.5, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, fill: "none" };
  return (
    <div className="flex shrink-0 items-center justify-center text-ink-soft">
      <svg className="h-6 w-4 lg:hidden" viewBox="0 0 16 24" focusable="false">
        <path d="M8 1v21M3.5 17.5 8 22l4.5-4.5" {...line} />
      </svg>
      <svg className="hidden h-4 w-6 lg:block" viewBox="0 0 24 16" focusable="false">
        <path d="M1 8h21M17.5 3.5 22 8l-4.5 4.5" {...line} />
      </svg>
    </div>
  );
}

function CheckIcon() {
  return (
    <svg
      className="h-5 w-5 shrink-0 text-accent-hover"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <circle cx="12" cy="12" r="9" />
      <path d="m8.5 12 2.5 2.5 4.5-5" />
    </svg>
  );
}

export function UnderTheHood() {
  return (
    <section className="border-t border-line bg-surface" aria-labelledby="hood-heading">
      <div className="max-w-6xl mx-auto px-4 py-12 md:px-8 md:py-16">
        <h2 id="hood-heading" className="font-serif text-2xl font-semibold text-ink md:text-3xl">
          {HOOD_HEADING}
        </h2>
        <p className="mt-3 max-w-3xl text-base text-ink-soft md:text-lg">{HOOD_INTRO}</p>

        <p className="sr-only" id="architecture-description">
          {ARCHITECTURE_DESCRIPTION}
        </p>
        <div
          className="mt-6 flex max-w-xl flex-col gap-1 md:mt-8 lg:max-w-none lg:flex-row lg:items-stretch lg:gap-2"
          aria-hidden="true"
        >
          {ARCHITECTURE.map((node, i) => (
            <div key={node.title} className="contents">
              {i > 0 && <Arrow />}
              <div className="min-w-0 flex-1 rounded-xl border border-line-strong bg-muted px-4 py-3">
                <p className="font-serif text-base font-semibold text-ink lg:text-[17px]">{node.title}</p>
                <p className="mt-0.5 text-base leading-snug text-ink-soft lg:text-sm">{node.detail}</p>
              </div>
            </div>
          ))}
        </div>

        <h3 className="mt-10 font-serif text-xl font-semibold text-ink">{STACK_HEADING}</h3>
        <ul className="mt-3 flex flex-wrap gap-2" aria-label="Stack">
          {STACK.map((item) => (
            <li
              key={item}
              className="rounded-xl border border-line-strong bg-surface px-3 py-1 text-base text-ink"
            >
              {item}
            </li>
          ))}
        </ul>

        <h3 className="mt-10 font-serif text-xl font-semibold text-ink">{DECISIONS_HEADING}</h3>
        <ul className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-3 md:gap-4">
          {DECISIONS.map((item) => (
            <li key={item.title} className="rounded-xl border border-line-strong bg-muted p-4">
              <h4 className="font-serif text-lg font-semibold leading-snug text-ink">{item.title}</h4>
              <p className="mt-1 text-base text-ink-soft">{item.text}</p>
            </li>
          ))}
        </ul>

        <p className="mt-8 flex items-start gap-2 text-base font-medium text-ink">
          <CheckIcon />
          {PROOF_LINE}
        </p>
      </div>
    </section>
  );
}
