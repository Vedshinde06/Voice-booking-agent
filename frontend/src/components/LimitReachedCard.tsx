/**
 * Shown in place of an error when a visitor has used up the demo allowance.
 * Calm, on-brand green: this is expected behaviour, not a failure.
 */
import { PRODUCT_NAME } from "../brand";
import { cn } from "@/lib/utils";

const CONTACT_LINKS = [
  { label: "Email", href: "mailto:vedantshinde501@gmail.com" },
  { label: "LinkedIn", href: "https://www.linkedin.com/in/vedant-shinde-66531a346" },
  { label: "GitHub", href: "https://github.com/Vedshinde06" },
] as const;

interface LimitReachedCardProps {
  className?: string;
}

export function LimitReachedCard({ className }: LimitReachedCardProps) {
  return (
    <section
      className={cn(
        "rounded-xl border border-accent/30 bg-accent-soft px-4 py-4 text-left",
        className
      )}
      role="status"
      aria-labelledby="limit-reached-title"
    >
      <h3 id="limit-reached-title" className="font-serif text-lg font-semibold text-ink">
        You've reached today's demo limit
      </h3>
      <p className="mt-1 text-sm text-ink-soft">
        {PRODUCT_NAME} is a portfolio demo with a small daily allowance so it stays free
        to run. Please come back tomorrow, or reach out and I'll set you up with access.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {CONTACT_LINKS.map(({ label, href }) => {
          const external = href.startsWith("http");
          return (
            <a
              key={label}
              href={href}
              {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
              className="inline-flex h-8 items-center rounded-lg border border-accent/40 bg-surface px-3 text-sm font-medium text-accent hover:bg-accent hover:text-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2"
            >
              {label}
            </a>
          );
        })}
      </div>
    </section>
  );
}
