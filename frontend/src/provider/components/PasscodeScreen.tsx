/**
 * Passcode gate shown in production before the portal loads any data.
 */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { PRODUCT_NAME } from "../../brand";

// Public demo passcode, baked into the bundle at build time. When unset the
// demo card is hidden.
const DEMO_PASSCODE = (import.meta.env.VITE_DEMO_PASSCODE ?? "").trim();

function DemoPasscodeCard({ passcode }: { passcode: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(passcode);
    } catch {
      return;
    }
    setCopied(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="mt-6 rounded-xl border border-accent/30 bg-accent-soft p-4">
      <p className="text-xs font-medium uppercase tracking-wide text-accent">Demo passcode</p>
      <div className="mt-2 flex items-center justify-between gap-3">
        <code className="font-mono text-base font-semibold text-ink">{passcode}</code>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex h-8 min-w-16 items-center justify-center rounded-lg border border-accent/40 bg-surface px-3 text-xs font-medium text-accent transition-colors hover:bg-accent hover:text-white"
        >
          <span aria-live="polite">{copied ? "Copied" : "Copy"}</span>
        </button>
      </div>
      <p className="mt-3 text-xs text-ink-soft">
        This is a demo portal. Patient data is sample data.
      </p>
    </div>
  );
}

interface PasscodeScreenProps {
  error: string | null;
  onUnlock: (passcode: string) => void;
}

export function PasscodeScreen({ error, onUnlock }: PasscodeScreenProps) {
  const [passcode, setPasscode] = useState("");

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const value = passcode.trim();
    if (value) onUnlock(value);
  };

  return (
    <div className="flex min-h-screen flex-col bg-page">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-3 px-4 sm:px-8">
          <div className="flex items-center gap-3">
            <span className="h-2.5 w-2.5 rounded-full bg-accent" aria-hidden="true" />
            <span className="font-serif text-lg font-semibold text-ink sm:text-xl">
              {PRODUCT_NAME}
            </span>
          </div>
          <a
            href="#/book"
            className="whitespace-nowrap text-sm font-medium text-accent transition-colors hover:text-accent-hover"
          >
            Back to booking
          </a>
        </div>
      </header>

      <main className="flex flex-1 items-center justify-center px-4 py-12">
        <form
          onSubmit={handleSubmit}
          className="w-full max-w-sm rounded-2xl border border-line bg-surface p-6 sm:p-8"
        >
          <h1 className="font-serif text-2xl font-semibold text-ink">Provider portal</h1>
          <p className="mt-1 text-sm text-ink-soft">Demo data only.</p>

          {DEMO_PASSCODE && <DemoPasscodeCard passcode={DEMO_PASSCODE} />}

          <label htmlFor="provider-passcode" className="mt-6 block text-sm font-medium text-ink">
            Passcode
          </label>
          <input
            id="provider-passcode"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={passcode}
            onChange={(event) => setPasscode(event.target.value)}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "provider-passcode-error" : undefined}
            className="mt-2 h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm text-ink focus:border-accent"
          />

          {error && (
            <p id="provider-passcode-error" role="alert" className="mt-2 text-sm text-danger">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={passcode.trim().length === 0}
            className="mt-5 inline-flex h-10 w-full items-center justify-center rounded-lg bg-accent px-4 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            Unlock
          </button>
        </form>
      </main>
    </div>
  );
}
