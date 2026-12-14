/**
 * Landing page at "#/": what the product is (a voice agent), an example call,
 * how a call goes, the safety limits, under the hood, and who built it. Mobile-first: one column below
 * 1024px and the two-column hero from 1024px (lg), top-aligned. Below 640px
 * (sm) the top bar shows only the demo button; the provider portal link
 * lives in the footer.
 *
 * One corner radius (rounded-xl) for the cards and buttons. Accent text on
 * the soft green uses accent-hover (#146048) so it passes 4.5:1.
 */
import { PRODUCT_NAME, TAGLINE } from "../brand";
import { BOOK_HREF, PROVIDER_HREF } from "../routes";
import { ExampleCall } from "./ExampleCall";
import { BuiltToBeSafe, HowACallGoes } from "./LandingSections";
import { UnderTheHood } from "./UnderTheHood";
import {
  CTA_NOTE,
  DEMO_HINT,
  FOOTER_BYLINE,
  FOOTER_LINKS,
  FOOTER_NOTE,
  HERO_BADGE,
  HERO_SECOND_LINE,
  HERO_SUPPORT,
  PRIMARY_CTA,
  REPO_URL,
} from "./landingContent";
import { PhoneIcon } from "./PhoneIcon";

const primaryButton =
  "inline-flex min-h-11 items-center justify-center rounded-xl bg-accent px-5 font-medium text-white transition-colors hover:bg-accent-hover";

/** Visually hidden note for links that open a new tab. */
function NewTabNote() {
  return <span className="sr-only"> (opens in new tab)</span>;
}

export function LandingPage() {
  return (
    <div className="min-h-screen bg-page flex flex-col">
      <header className="h-16 border-b border-line bg-surface">
        <div className="max-w-6xl mx-auto px-4 md:px-8 h-full flex items-center justify-between gap-4">
          <div className="flex shrink-0 items-center gap-3">
            <span className="w-2.5 h-2.5 rounded-full bg-accent" aria-hidden="true" />
            <span className="font-serif text-xl font-semibold text-ink">{PRODUCT_NAME}</span>
          </div>
          <nav className="flex items-center gap-2 whitespace-nowrap text-sm sm:gap-4" aria-label="Main">
            <a
              href={PROVIDER_HREF}
              className="group hidden min-h-11 items-center gap-1 rounded-xl px-2 font-medium text-ink-soft transition-colors hover:text-ink hover:underline hover:underline-offset-4 sm:inline-flex"
            >
              Provider portal
              <span aria-hidden="true" className="inline-block transition-transform group-hover:translate-x-0.5">
                →
              </span>
            </a>
            <a href={BOOK_HREF} className={primaryButton}>
              Try the demo
            </a>
          </nav>
        </div>
      </header>

      <main className="flex-1">
        {/* Hero: text column top-aligned with the example call card. */}
        <section className="max-w-6xl mx-auto px-4 pt-6 pb-12 grid grid-cols-1 gap-8 md:px-8 md:pb-14 lg:pb-16 lg:grid-cols-[minmax(0,1fr)_420px] lg:gap-12 lg:items-start">
          <div className="min-w-0">
            <p className="inline-flex items-center gap-1.5 rounded-xl bg-accent-soft px-2.5 py-0.5 text-[13px] font-semibold text-accent-hover">
              <PhoneIcon className="h-3.5 w-3.5" />
              {HERO_BADGE}
            </p>
            <h1 className="mt-3 font-serif text-4xl font-semibold leading-tight tracking-tight text-ink sm:text-5xl lg:text-6xl">
              {TAGLINE}
            </h1>
            <p className="mt-4 max-w-2xl text-pretty text-base text-ink md:text-lg">
              {PRODUCT_NAME} {HERO_SUPPORT}
            </p>
            <p className="mt-1 max-w-2xl text-base text-ink-soft md:text-lg">{HERO_SECOND_LINE}</p>
            <p className="mt-4 max-w-xl text-[15px] font-medium text-accent-hover">{DEMO_HINT}</p>
            <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center">
              <a
                href={BOOK_HREF}
                className={`${primaryButton} h-12 gap-2 text-base`}
                aria-describedby="demo-call-note"
              >
                <PhoneIcon className="h-[18px] w-[18px]" />
                {PRIMARY_CTA}
              </a>
              <a
                href={REPO_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-12 items-center justify-center rounded-xl bg-accent-soft px-5 text-base font-medium text-accent-hover transition-colors hover:bg-accent-soft-hover"
              >
                View the code
                <NewTabNote />
              </a>
            </div>
            <p id="demo-call-note" className="mt-3 text-sm text-ink-soft">
              {CTA_NOTE}
            </p>
          </div>

          <ExampleCall />
        </section>

        <HowACallGoes />
        <BuiltToBeSafe />
        <UnderTheHood />
      </main>

      <footer className="border-t border-line bg-page">
        <div className="max-w-6xl mx-auto px-4 py-6 flex flex-col items-start gap-3 md:px-8 lg:flex-row lg:items-center lg:justify-between lg:gap-6">
          <div className="text-base text-ink-soft md:text-sm">
            <p className="text-ink">{FOOTER_BYLINE}</p>
            <p className="mt-1">{FOOTER_NOTE}</p>
          </div>
          <ul className="flex flex-wrap items-center gap-x-5 text-base md:text-sm" aria-label="Links">
            {FOOTER_LINKS.map((link) => {
              const external = link.href.startsWith("http");
              return (
                <li key={link.label}>
                  <a
                    href={link.href}
                    className="inline-flex min-h-11 items-center font-medium text-accent transition-colors hover:text-accent-hover hover:underline hover:underline-offset-4"
                    {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
                  >
                    {link.label}
                    {external && <NewTabNote />}
                  </a>
                </li>
              );
            })}
          </ul>
        </div>
      </footer>
    </div>
  );
}
