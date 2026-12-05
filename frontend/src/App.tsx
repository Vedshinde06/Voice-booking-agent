/**
 * App shell — header, tab switch, centred card.
 * Voice panel is a placeholder in this step.
 */
import { useState } from "react";
import { ChatWindow } from "./components/ChatWindow";
import { useChat } from "./hooks/useChat";

type Tab = "voice" | "chat";

function App() {
  const [activeTab, setActiveTab] = useState<Tab>("voice");
  const { messages, loading, error, send, retry, reset } = useChat();

  return (
    <div className="min-h-screen bg-page">
      {/* Header */}
      <header className="h-16 border-b border-line bg-surface">
        <div className="max-w-5xl mx-auto px-6 h-full flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="w-6 h-6 rounded-md bg-accent" aria-hidden="true" />
            <span className="font-semibold text-ink">Booking Assistant</span>
          </div>
          <nav className="inline-flex rounded-full bg-muted p-1" role="tablist" aria-label="Interface selection">
            <button
              role="tab"
              id="tab-voice"
              aria-selected={activeTab === "voice"}
              aria-controls="panel-voice"
              onClick={() => setActiveTab("voice")}
              className={`h-9 px-4 rounded-full text-sm font-medium transition-colors duration-150 ${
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
              className={`h-9 px-4 rounded-full text-sm font-medium transition-colors duration-150 ${
                activeTab === "chat"
                  ? "bg-surface text-ink shadow-sm"
                  : "text-ink-soft hover:text-ink"
              }`}
            >
              Chat
            </button>
          </nav>
        </div>
      </header>

      {/* Mobile note */}
      <div className="min-[900px]:hidden text-center py-3 text-sm text-ink-soft">
        Best viewed on a desktop browser.
      </div>

      {/* Main card */}
      <main className="max-w-3xl mx-auto px-6 py-8">
        <div className="rounded-2xl border border-line bg-surface shadow-sm overflow-hidden h-[calc(100vh-14rem)] min-h-[520px] max-h-[760px]">
          {/* Voice panel — placeholder */}
          <div
            id="panel-voice"
            role="tabpanel"
            aria-labelledby="tab-voice"
            hidden={activeTab !== "voice"}
            className="h-full flex items-center justify-center px-6"
          >
            <p className="text-ink-soft">Voice call is being redesigned.</p>
          </div>

          {/* Chat panel */}
          <div
            id="panel-chat"
            role="tabpanel"
            aria-labelledby="tab-chat"
            hidden={activeTab !== "chat"}
            className="h-full"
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
      </main>

      {/* Footer */}
      <footer className="text-center text-xs text-ink-soft py-6">
        Demo project. Please don't share real personal information.
      </footer>
    </div>
  );
}

export default App;