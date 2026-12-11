/**
 * App shell — routes between the landing page, the patient booking experience
 * and the provider portal, then renders the patient header and two-column layout.
 */
import { useEffect, useState } from "react";
import { ChatWindow } from "./components/ChatWindow";
import { VoiceCall } from "./components/VoiceCall";
import { useChat } from "./hooks/useChat";
import { useHashRoute } from "./hooks/useHashRoute";
import { ProviderPortal } from "./provider/ProviderPortal";
import { LandingPage } from "./landing/LandingPage";
import { PROGRESS_STEPS } from "./bookingSteps";
import { PRODUCT_NAME } from "./brand";

type Tab = "voice" | "chat";


function mapStepToProgress(step: string): number {
  switch (step) {
    case "collect_user":
      return 0;
    case "choose_provider":
      return 1;
    case "collect_date":
    case "offer_slots":
      return 2;
    case "await_confirmation":
      return 3;
    case "completed":
      return 4;
    default:
      return 0;
  }
}

function ProgressSheet({ step }: { step: string }) {
  const progressIndex = mapStepToProgress(step);

  return (
    <nav aria-label="Booking progress" className="mt-8">
      <ol className="space-y-5 relative">
        {/* Connector line */}
        <div
          className="absolute left-[8px] top-0 h-full w-px bg-line pointer-events-none"
          aria-hidden="true"
        />
        {PROGRESS_STEPS.map((s, i) => {
          const isDone = i < progressIndex || (step === "completed" && i < 4);
          const isCurrent = i === progressIndex && step !== "completed";

          return (
            <li key={s.key} className="relative flex items-start gap-3">
              <div
                className={`relative flex-shrink-0 w-5 h-5 rounded-full border-2 flex items-center justify-center transition-colors duration-200 ${
                  isDone
                    ? "bg-accent border-accent"
                    : isCurrent
                    ? "bg-surface border-accent"
                    : "bg-surface border-line"
                }`}
                aria-current={isCurrent ? "step" : undefined}
              >
                {isDone ? (
                  <svg
                    className="w-3 h-3 text-white"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={3}
                    aria-hidden="true"
                  >
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                ) : isCurrent ? (
                  <span className="w-2 h-2 rounded-full bg-accent" aria-hidden="true" />
                ) : null}
              </div>
              <span
                className={`text-sm leading-tight mt-0.5 transition-colors duration-200 ${
                  isDone || isCurrent ? "text-ink font-medium" : "text-ink-soft"
                }`}
              >
                {s.label}
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function PatientApp() {
  const [activeTab, setActiveTab] = useState<Tab>("voice");
  const { messages, loading, error, send, retry, reset, currentStep } = useChat();

  return (
    <div className="min-h-screen bg-page">
      {/* Header */}
      <header className="h-16 border-b border-line bg-surface">
        <div className="max-w-6xl mx-auto px-8 h-full flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="w-2.5 h-2.5 rounded-full bg-accent" aria-hidden="true" />
            <a
              href="#/"
              className="font-serif text-xl font-semibold text-ink transition-colors hover:text-accent"
            >
              {PRODUCT_NAME}
            </a>
          </div>
          <div className="flex items-center gap-2 sm:gap-4">
            <nav className="inline-flex rounded-full bg-muted p-1" role="tablist" aria-label="Interface selection">
              <button
                role="tab"
                id="tab-voice"
                aria-selected={activeTab === "voice"}
                aria-controls="panel-voice"
                onClick={() => setActiveTab("voice")}
                className={`h-9 px-3 sm:px-4 rounded-full text-sm font-medium transition-colors duration-150 ${
                  activeTab === "voice"
                    ? "bg-surface text-ink shadow-sm"
                    : "text-ink-soft hover:text-ink"
                }`}
              >
                Voice
              </button>
              <button
                role="tab"
                id="tab-chat"
                aria-selected={activeTab === "chat"}
                aria-controls="panel-chat"
                onClick={() => setActiveTab("chat")}
                className={`h-9 px-3 sm:px-4 rounded-full text-sm font-medium transition-colors duration-150 ${
                  activeTab === "chat"
                    ? "bg-surface text-ink shadow-sm"
                    : "text-ink-soft hover:text-ink"
                }`}
              >
                Chat
              </button>
            </nav>
            <a
              href="#/provider"
              className="inline-flex h-9 items-center gap-1 whitespace-nowrap rounded-full bg-accent-soft px-3 text-xs font-medium text-accent transition-colors hover:bg-accent hover:text-white sm:px-4 sm:text-sm"
            >
              Provider portal
              <span aria-hidden="true">↗</span>
            </a>
          </div>
        </div>
      </header>

      {/* Mobile note */}
      <div className="min-[900px]:hidden text-center py-3 text-sm text-ink-soft">
        Best viewed on a desktop browser.
      </div>

      {/* Main two-column layout */}
      <main className="max-w-6xl mx-auto px-8 py-8">
        <div className="hidden min-[900px]:grid grid-cols-[300px_minmax(0,1fr)] gap-10 h-[calc(100vh-4rem)] items-stretch">
          {/* Left column: Progress sheet (hidden on Voice tab) */}
          <aside className="sticky top-8 self-start px-4">
            <h1 className="font-serif text-3xl font-semibold leading-tight text-ink">Book a visit</h1>
            <p className="text-sm text-ink-soft mt-3">
              Tell the assistant who you'd like to see and when. The doctor approves every booking.
            </p>
            {activeTab === "chat" && <ProgressSheet step={currentStep} />}
            <p className="mt-10 text-xs text-ink-soft">
              Demo project. Please don't share real personal information.
            </p>
          </aside>

          {/* Right column: Active panel */}
          <div className="min-h-0 flex flex-col">
            {/* Voice panel */}
            <div
              id="panel-voice"
              role="tabpanel"
              aria-labelledby="tab-voice"
              hidden={activeTab !== "voice"}
              className="flex-1"
            >
              <VoiceCall />
            </div>

            {/* Chat panel */}
            <div
              id="panel-chat"
              role="tabpanel"
              aria-labelledby="tab-chat"
              hidden={activeTab !== "chat"}
              className="flex-1 rounded-2xl border border-line bg-surface flex flex-col overflow-hidden"
            >
              <ChatWindow
                messages={messages}
                loading={loading}
                error={error}
                onSend={send}
                onRetry={retry}
                onNewChat={reset}
              />
            </div>
          </div>
        </div>

        {/* Single column fallback below 900px */}
        <div className="min-[900px]:hidden">
          <div className="rounded-2xl border border-line bg-surface flex flex-col overflow-hidden h-[calc(100vh-4rem)] min-h-[520px] max-h-[760px]">
            <div
              id="panel-voice"
              role="tabpanel"
              aria-labelledby="tab-voice"
              hidden={activeTab !== "voice"}
              className="flex-1"
            >
              <VoiceCall />
            </div>
            <div
              id="panel-chat"
              role="tabpanel"
              aria-labelledby="tab-chat"
              hidden={activeTab !== "chat"}
              className="flex-1"
            >
              <ChatWindow
                messages={messages}
                loading={loading}
                error={error}
                onSend={send}
                onRetry={retry}
                onNewChat={reset}
              />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}

function App() {
  const route = useHashRoute();

  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [route]);

  if (route === "provider") return <ProviderPortal />;
  if (route === "book") return <PatientApp />;
  return <LandingPage />;
}

export default App;