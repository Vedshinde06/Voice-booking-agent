/**
 * Landing page at "#/": what the product is, how a booking flows, and who built it.
 * Mobile-first: one column below 768px, stacked hero with 2x2 steps from
 * 768px, and the two-column desktop layout from 1024px (lg).
 */
import { AppointmentSlip } from "../components/MessageBubble";
import { PROGRESS_STEPS } from "../bookingSteps";
import { PRODUCT_NAME, TAGLINE } from "../brand";
import { BOOK_HREF, PROVIDER_HREF } from "../routes";
import type { BookingResponse } from "../types";

// Made-up appointment (one of the demo doctors), only used to show what a
// confirmation slip looks like. id 0 hides the reference line and skips the
// slip's de-duplication.
const SAMPLE_BOOKING: BookingResponse = {
  id: 0,
  provider_id: 0,
  provider_name: "Dr. Priya Shah",
  specialization: "Physiotherapy",
  service_id: 0,
  service_name: "Physiotherapy Session",
  start_time: "2026-01-15T10:30:00+05:30",
  end_time: "2026-01-15T11:00:00+05:30",
  status: "pending",
};

const CONTACT_LINKS = [
  { label: "Email", href: "mailto:vedantshinde501@gmail.com" },
  { label: "LinkedIn", href: "https://www.linkedin.com/in/vedant-shinde-66531a346" },
  { label: "GitHub", href: "https://github.com/Vedshinde06" },
] as const;

export function LandingPage() {
  return (
    <div className="min-h-screen bg-page flex flex-col">
      <header className="h-16 border-b border-line bg-surface">
        <div className="max-w-6xl mx-auto px-4 md:px-8 h-full flex items-center justify-between gap-4">
          <div className="flex shrink-0 items-center gap-3">
            <span className="w-2.5 h-2.5 rounded-full bg-accent" aria-hidden="true" />
            <span className="font-serif text-xl font-semibold text-ink">{PRODUCT_NAME}</span>
          </div>
          <nav className="flex items-center gap-4 whitespace-nowrap text-sm font-medium md:gap-6" aria-label="Main">
            <a href={BOOK_HREF} className="text-ink-soft transition-colors hover:text-ink">
              Book a visit
            </a>
            <a href={PROVIDER_HREF} className="text-ink-soft transition-colors hover:text-ink">
              Provider portal
            </a>
          </nav>
        </div>
      </header>

      <main className="flex-1">
        {/* Hero */}
        <section className="max-w-6xl mx-auto px-4 pt-10 pb-16 grid grid-cols-1 gap-10 md:px-8 md:pt-16 md:pb-20 lg:pt-20 lg:pb-24 lg:grid-cols-[minmax(0,1fr)_420px] lg:gap-16 lg:items-center">
          <div className="min-w-0">
            <h1 className="font-serif text-5xl sm:text-6xl lg:text-7xl font-semibold leading-none tracking-tight text-ink">
              {PRODUCT_NAME}
            </h1>
            <p className="mt-4 font-serif text-2xl leading-snug text-accent md:mt-5 md:text-3xl">
              {TAGLINE}
            </p>
            <p className="mt-4 max-w-xl text-base text-ink-soft md:mt-5 md:text-lg">
              Tell {PRODUCT_NAME} who you'd like to see and when, by voice or chat, and it books
              the visit for the doctor to approve.
            </p>
            <div className="mt-8 flex flex-col gap-3 md:mt-10 md:flex-row md:items-center md:gap-4">
              <a
                href={BOOK_HREF}
                className="inline-flex h-12 w-full items-center justify-center rounded-full bg-accent md:w-auto px-6 text-base font-medium text-white transition-colors hover:bg-accent-hover"
              >
                Try the voice call
              </a>
              <a
                href={PROVIDER_HREF}
                className="inline-flex h-12 w-full items-center justify-center gap-1 rounded-full bg-accent-soft md:w-auto px-6 text-base font-medium text-accent transition-colors hover:bg-accent hover:text-white"
              >
                Provider portal
              </a>
            </div>
          </div>

          <figure className="min-w-0">
            <AppointmentSlip booking={SAMPLE_BOOKING} showStatus={false} />
            <figcaption className="mt-3 text-xs text-ink-soft">
              Sample slip with made-up data, not a real appointment.
            </figcaption>
          </figure>
        </section>

        {/* How a booking flows */}
        <section className="border-t border-line bg-surface" aria-labelledby="flow-heading">
          <div className="max-w-6xl mx-auto px-4 py-12 md:px-8 md:py-16 lg:py-20">
            <h2 id="flow-heading" className="font-serif text-2xl font-semibold text-ink md:text-3xl">
              How a booking flows
            </h2>
            <ol className="mt-8 grid grid-cols-1 gap-4 md:mt-10 md:grid-cols-2 md:gap-6 lg:grid-cols-4">
              {PROGRESS_STEPS.map((step, i) => (
                <li key={step.key} className="rounded-2xl border border-line bg-page p-6">
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent tabular-nums">
                    {i + 1}
                  </span>
                  <p className="mt-4 font-serif text-xl font-semibold text-ink">{step.label}</p>
                </li>
              ))}
            </ol>
            <p className="mt-8 text-sm text-ink-soft">
              The booking stays pending until the doctor approves it in the provider portal.
            </p>
          </div>
        </section>
      </main>

      <footer className="border-t border-line bg-page">
        <div className="max-w-6xl mx-auto px-4 py-8 flex flex-col items-start gap-3 text-sm md:px-8 md:flex-row md:items-center md:justify-between">
          <p className="text-ink-soft">Portfolio project by Vedant Shinde</p>
          <ul className="flex flex-wrap items-center gap-x-6 gap-y-2">
            {CONTACT_LINKS.map((link) => (
              <li key={link.label}>
                <a
                  href={link.href}
                  className="font-medium text-accent transition-colors hover:text-accent-hover"
                  {...(link.href.startsWith("http")
                    ? { target: "_blank", rel: "noopener noreferrer" }
                    : {})}
                >
                  {link.label}
                </a>
              </li>
            ))}
          </ul>
        </div>
      </footer>
    </div>
  );
}
