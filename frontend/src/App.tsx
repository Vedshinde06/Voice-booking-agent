/**
 * Main App component - Tabbed interface with Voice and Chat.
 * Editorial layout with strong visual hierarchy.
 */
import { useState } from "react";
import { VoiceCall } from "./components/VoiceCall";
import { ChatWindow } from "./components/ChatWindow";
import { useChat } from "./hooks/useChat";
import { Mic, MessageSquare } from "lucide-react";
import { cn } from "@/lib/utils";

type Tab = "voice" | "chat";

function App() {
  const [activeTab, setActiveTab] = useState<Tab>("voice");
  const { messages, loading, error, send, retry, reset, sessionId } = useChat();

  const tabs = [
    { id: "voice", label: "Voice", icon: Mic, desc: "Talk to the assistant" },
    { id: "chat", label: "Chat", icon: MessageSquare, desc: "Type your request" },
  ] as const;

  return (
    <div className="flex h-screen w-full bg-background">
      {/* Left Rail - Brand & Navigation */}
      <aside className="hidden lg:flex lg:w-64 flex-col border-r border-border bg-background/50 backdrop-blur-xl">
        <div className="flex h-20 items-center px-6 border-b border-border">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <Mic className="h-6 w-6 text-primary" />
            </div>
            <div>
              <h1 className="font-display font-semibold text-xl text-foreground tracking-tight">Booking<br />Assistant</h1>
              <p className="text-[11px] text-muted-foreground uppercase tracking-wider">Demo v1.0</p>
            </div>
          </div>
        </div>

        <nav className="flex-1 px-4 py-6 space-y-2" role="tablist" aria-label="Main navigation">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                role="tab"
                id={`tab-${tab.id}`}
                aria-selected={isActive}
                aria-controls={`panel-${tab.id}`}
                onClick={() => setActiveTab(tab.id as Tab)}
                className={cn(
                  "relative flex w-full items-start gap-3 rounded-xl p-4 transition-all duration-200",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
                  isActive
                    ? "bg-primary text-primary-foreground shadow-lg"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                <div
                  className={cn(
                    "flex h-10 w-10 shrink-0 items-center justify-center rounded-lg transition-transform",
                    isActive ? "bg-primary/20 scale-100" : "bg-transparent hover:scale-105"
                  )}
                >
                  <Icon className={cn("h-5 w-5 transition-colors", isActive ? "text-primary" : "text-muted-foreground")} />
                </div>
                <div className="text-left min-w-0">
                  <p className={cn("font-medium text-sm leading-tight", isActive ? "text-primary-foreground" : "text-foreground")}>
                    {tab.label}
                  </p>
                  <p className={cn("text-[11px] leading-normal mt-0.5 truncate", isActive ? "text-primary-foreground/70" : "text-muted-foreground")}>
                    {tab.desc}
                  </p>
                </div>
                {isActive && (
                  <span className="absolute right-0 top-1/2 -translate-y-1/2 h-6 w-px bg-primary/30" aria-hidden="true" />
                )}
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-border">
          <p className="text-[11px] text-muted-foreground text-center">
            Demo only — no real personal data
          </p>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 flex flex-col overflow-hidden">
        {/* Mobile Tab Bar */}
        <div className="lg:hidden flex h-14 shrink-0 items-center justify-between border-b border-border px-4 bg-background">
          <h1 className="font-display font-semibold text-lg text-foreground">Booking Assistant</h1>
          <div className="flex items-center gap-1 bg-muted p-1 rounded-lg" role="tablist" aria-label="Select interface">
            {tabs.map((tab) => {
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  aria-selected={isActive}
                  aria-controls={`panel-${tab.id}`}
                  onClick={() => setActiveTab(tab.id as Tab)}
                  className={cn(
                    "flex h-9 items-center gap-1.5 rounded-md px-3 text-sm font-medium transition-all",
                    isActive
                      ? "bg-background text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Tab Panels */}
        <div className="flex-1 overflow-hidden relative">
          <div
            id="panel-voice"
            role="tabpanel"
            aria-labelledby="tab-voice"
            hidden={activeTab !== "voice"}
            className="absolute inset-0"
          >
            <VoiceCall />
          </div>

          <div
            id="panel-chat"
            role="tabpanel"
            aria-labelledby="tab-chat"
            hidden={activeTab !== "chat"}
            className="absolute inset-0 flex flex-col"
          >
            <ChatWindow
              messages={messages}
              loading={loading}
              error={error}
              onSend={send}
              onRetry={retry}
              onNewChat={reset}
              sessionId={sessionId}
            />
          </div>
        </div>
      </main>
    </div>
  );
}

export default App;