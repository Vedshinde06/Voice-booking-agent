/**
 * Provider portal header: brand, doctor selector and a way back to booking.
 */
import { PRODUCT_NAME } from "../../brand";
import type { Provider, ProviderSelection } from "../types";

interface ProviderHeaderProps {
  providers: Provider[];
  selectedProviderId: ProviderSelection;
  onSelectProvider: (selection: ProviderSelection) => void;
  /** Present only when the portal is passcode-protected. */
  onLock?: () => void;
}

export function ProviderHeader({
  providers,
  selectedProviderId,
  onSelectProvider,
  onLock,
}: ProviderHeaderProps) {
  return (
    <header className="border-b border-line bg-surface">
      <div className="mx-auto flex min-h-16 max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-8 lg:h-16 lg:py-0">
        <div className="flex min-w-0 items-center gap-3">
          <span className="h-2.5 w-2.5 rounded-full bg-accent" aria-hidden="true" />
          <a
            href="#/"
            className="whitespace-nowrap font-serif text-lg font-semibold text-ink transition-colors hover:text-accent sm:text-xl"
          >
            {PRODUCT_NAME}
          </a>
          <span className="hidden text-line sm:inline" aria-hidden="true">
            |
          </span>
          <span className="hidden text-sm font-medium text-ink-soft sm:inline">
            Provider portal
          </span>
        </div>

        <div className="flex items-center gap-3 sm:gap-4">
          <label className="flex items-center gap-2 text-sm text-ink-soft">
            <span className="hidden sm:inline">Doctor</span>
            <select
              aria-label="Select doctor"
              value={
                selectedProviderId === "all" ? "all" : String(selectedProviderId)
              }
              onChange={(event) =>
                onSelectProvider(
                  event.target.value === "all"
                    ? "all"
                    : Number(event.target.value)
                )
              }
              className="h-9 max-w-[220px] rounded-full border border-line bg-surface px-3 text-sm text-ink focus:border-accent"
            >
              <option value="all">All doctors</option>
              {providers.map((provider) => (
                <option key={provider.id} value={provider.id}>
                  {provider.name} · {provider.specialization}
                </option>
              ))}
            </select>
          </label>

          <a
            href="#/book"
            className="whitespace-nowrap text-sm font-medium text-accent transition-colors hover:text-accent-hover"
          >
            Back to booking
          </a>

          {onLock && (
            <button
              type="button"
              onClick={onLock}
              className="whitespace-nowrap text-sm font-medium text-ink-soft transition-colors hover:text-ink"
            >
              Lock
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
