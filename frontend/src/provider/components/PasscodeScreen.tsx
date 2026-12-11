/**
 * Passcode gate shown in production before the portal loads any data.
 */
import { useState, type FormEvent } from "react";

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
              Booking Assistant
            </span>
          </div>
          <a
            href="#/"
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
