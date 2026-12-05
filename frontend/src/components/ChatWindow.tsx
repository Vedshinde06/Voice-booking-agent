/**
 * Main chat window component - SaaS-grade with full feature set.
 */
import React from "react";
import { MessageBubble } from "./MessageBubble";
import { ChatInput } from "./ChatInput";
import { MessageSquare, Plus, Settings, HelpCircle, Trash2 } from "lucide-react";
import type { Message } from "../types";

interface ChatWindowProps {
  messages: Message[];
  loading: boolean;
  error: { message: string; originalMessage: string } | null;
  onSend: (message: string) => void;
  onRetry: () => void;
  onNewChat: () => void;
  sessionId: string;
}

function WelcomeState({ sessionId, onQuickAction }: { sessionId: string; onQuickAction: (text: string) => void }) {
  const quickActions = [
    { label: "Book appointment", icon: MessageSquare },
    { label: "Check availability", icon: MessageSquare },
    { label: "Modify booking", icon: MessageSquare },
  ];

  return (
    <div className="flex h-full items-center justify-center px-6 py-12">
      <div className="text-center max-w-xl animate-in stagger-1">
        <div className="flex h-16 w-16 mx-auto mb-6 items-center justify-center rounded-2xl bg-primary/10">
          <MessageSquare className="h-8 w-8 text-primary" />
        </div>
        <h2 className="font-display font-semibold text-2xl lg:text-3xl text-foreground tracking-tight mb-3">
          Start a Conversation
        </h2>
        <p className="text-muted-foreground text-base leading-relaxed mb-8 max-w-md mx-auto">
          I can help you book, modify, or check appointments. Choose an action below or type your request.
        </p>
        
        <div className="flex flex-wrap items-center justify-center gap-2 mb-8">
          {quickActions.map((action, i) => {
            const Icon = action.icon;
            return (
              <button
                key={action.label}
                onClick={() => onQuickAction(action.label)}
                className="group inline-flex items-center gap-2 rounded-xl border border-border bg-background px-4 py-2.5 text-sm font-medium text-foreground hover:bg-accent hover:border-primary/30 transition-all duration-200 animate-in"
                style={{ animationDelay: `${i * 80}ms` }}
              >
                <Icon className="h-4 w-4 text-muted-foreground group-hover:text-primary transition-colors" />
                {action.label}
              </button>
            );
          })}
        </div>

        <div className="flex items-center justify-center gap-2 text-[11px] text-muted-foreground">
          <span className="flex h-5 w-5 items-center justify-center rounded bg-muted">
            <svg className="h-3 w-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2z" />
            </svg>
          </span>
          <span>Session: {sessionId.slice(0, 8)}\u2026</span>
        </div>
      </div>
    </div>
  );
}

function MessageList({ 
  messages, 
  loading, 
  messagesEndRef,
  onCopy,
  onRetryMessage,
}: {
  messages: Message[];
  loading: boolean;
  messagesEndRef: React.RefObject<HTMLDivElement | null>;
  onCopy: (text: string) => void;
  onRetryMessage: (messageId: string) => void;
}) {
  return (
    <div className="h-full overflow-y-auto p-4 lg:p-6 space-y-4 scrollbar-thin" role="log" aria-live="polite">
      {messages.map((msg, index) => (
        <MessageBubble 
          key={msg.id} 
          message={msg} 
          index={index}
          onCopy={() => onCopy(msg.content)}
          onRetry={() => onRetryMessage(msg.id)}
          loading={loading}
        />
      ))}

      {loading && (
        <div className="flex items-center justify-center gap-3 py-4 animate-in stagger-1" aria-live="polite">
          <div className="flex gap-1">
            <span className="h-2 w-2 rounded-full bg-primary animate-bounce" style={{ animationDelay: '0ms' }} />
            <span className="h-2 w-2 rounded-full bg-primary animate-bounce" style={{ animationDelay: '120ms' }} />
            <span className="h-2 w-2 rounded-full bg-primary animate-bounce" style={{ animationDelay: '240ms' }} />
          </div>
          <span className="text-sm text-muted-foreground font-medium">Assistant is typing\u2026</span>
        </div>
      )}

      <div ref={messagesEndRef} />
    </div>
  );
}

export function ChatWindow({
  messages,
  loading,
  error,
  onSend,
  onRetry,
  onNewChat,
  sessionId,
}: ChatWindowProps) {
  const messagesEndRef = React.useRef<HTMLDivElement | null>(null);
  const [showSessionInfo, setShowSessionInfo] = React.useState(false);

  React.useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const showWelcome = messages.length === 0;

  const handleCopy = React.useCallback((text: string) => {
    navigator.clipboard.writeText(text);
  }, []);

  const handleRetryMessage = React.useCallback((messageId: string) => {
    const msg = messages.find(m => m.id === messageId);
    if (msg && msg.role === 'user') {
      onSend(msg.content);
    }
  }, [messages, onSend]);

  const handleQuickAction = React.useCallback((text: string) => {
    onSend(text);
  }, [onSend]);

  return (
    <div className="flex h-full flex-col bg-background">
      {/* Desktop Header with Actions */}
      <header className="hidden lg:flex lg:h-14 shrink-0 items-center justify-between border-b border-border px-6 bg-background/80 backdrop-blur">
        <div className="flex items-center gap-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary/10">
            <MessageSquare className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="font-display font-semibold text-lg text-foreground">Appointment Booking</h1>
            <p className="text-[10px] text-muted-foreground">AI Assistant</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Session Info Dropdown */}
          <div className="relative">
            <button
              onClick={() => setShowSessionInfo(!showSessionInfo)}
              className="flex items-center gap-2 h-9 px-3 rounded-xl border border-border bg-background hover:bg-accent transition-colors text-sm font-medium text-foreground"
            >
              <span className="font-mono text-[11px] bg-muted px-2 py-0.5 rounded">{sessionId.slice(0, 8)}…</span>
            </button>
            {showSessionInfo && (
              <div className="absolute right-0 top-full mt-2 w-64 rounded-xl bg-background border border-border shadow-xl p-3 animate-in z-10">
                <div className="space-y-2 text-sm">
                  <div className="flex items-center justify-between text-[10px] text-muted-foreground uppercase tracking-wide">
                    <span>Session ID</span>
                    <button onClick={() => navigator.clipboard.writeText(sessionId)} className="text-primary hover:underline">Copy</button>
                  </div>
                  <div className="border-t border-border pt-2">
                    <button onClick={onNewChat} className="w-full flex items-center gap-2 px-3 py-2 rounded-lg hover:bg-accent transition-colors text-red-600">
                      <Trash2 className="h-4 w-4" />
                      New Conversation
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Settings */}
          <button className="h-9 w-9 rounded-xl hover:bg-muted transition-colors flex items-center justify-center" aria-label="Settings">
            <Settings className="h-4 w-4 text-muted-foreground" />
          </button>
          <button className="h-9 w-9 rounded-xl hover:bg-muted transition-colors flex items-center justify-center" aria-label="Help">
            <HelpCircle className="h-4 w-4 text-muted-foreground" />
          </button>

          {/* New Chat Button */}
          <button
            onClick={onNewChat}
            disabled={loading}
            className="h-9 px-4 rounded-xl bg-primary text-primary-foreground font-medium text-sm hover:shadow-[0_4px_20px_rgba(234,88,12,0.3)] transition-all disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Plus className="h-4 w-4 mr-1.5" />
            New Chat
          </button>
        </div>
      </header>

      {/* Mobile Header */}
      <header className="lg:hidden flex h-14 shrink-0 items-center justify-between border-b border-border px-4 bg-background">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-primary/10">
            <MessageSquare className="h-5 w-5 text-primary" />
          </div>
          <h1 className="font-semibold text-foreground">Chat</h1>
        </div>
        <div className="flex items-center gap-1">
          <button onClick={onNewChat} disabled={loading} className="h-8 w-8 rounded-lg hover:bg-muted transition-colors flex items-center justify-center" aria-label="New chat">
            <Plus className="h-4 w-4" />
          </button>
        </div>
      </header>

      {/* Messages Area */}
      <div className="flex-1 overflow-hidden relative">
        {showWelcome ? (
          <WelcomeState sessionId={sessionId} onQuickAction={handleQuickAction} />
        ) : (
          <MessageList
            messages={messages}
            loading={loading}
            messagesEndRef={messagesEndRef}
            onCopy={handleCopy}
            onRetryMessage={handleRetryMessage}
          />
        )}

        {/* Chat Input */}
        <ChatInput
          onSend={onSend}
          disabled={loading}
          onRetry={onRetry}
          error={error}
        />
      </div>
    </div>
  );
}