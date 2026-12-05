/**
 * Chat window — message list, empty state, input area.
 */
import React from "react";
import { MessageBubble } from "./MessageBubble";
import { ChatInput } from "./ChatInput";

import type { Message } from "../types";

interface ChatWindowProps {
  messages: Message[];
  loading: boolean;
  error: { message: string; originalMessage: string } | null;
  onSend: (message: string) => void;
  onRetry: () => void;
  onNewChat: () => void;
}

function EmptyState({ onQuickAction }: { onQuickAction: (text: string) => void }) {
  return (
    <div className="flex flex-col items-center justify-center h-full px-6 text-center">
      <h2 className="text-xl font-semibold text-ink mb-2">Book an appointment</h2>
      <p className="text-sm text-ink-soft mb-6 max-w-sm">
        Tell me who you'd like to see and when. I'll find a time that works.
      </p>
      <button
        onClick={() => onQuickAction("I'd like to book an appointment")}
        className="rounded-full border border-line px-4 h-9 text-sm hover:bg-muted transition-colors"
      >
        Book an appointment
      </button>
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="flex items-center gap-1.5 px-4 py-2.5" aria-label="Assistant is typing">
      <span className="w-1.5 h-1.5 rounded-full bg-ink-soft animate-typing-dots" />
      <span className="w-1.5 h-1.5 rounded-full bg-ink-soft animate-typing-dots" />
      <span className="w-1.5 h-1.5 rounded-full bg-ink-soft animate-typing-dots" />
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
}: ChatWindowProps) {
  const messagesEndRef = React.useRef<HTMLDivElement>(null);
  const listRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  const handleQuickAction = React.useCallback((text: string) => {
    onSend(text);
  }, [onSend]);

  const hasMessages = messages.length > 0;

  return (
    <div className="flex flex-col h-full">
      {/* Top row */}
      <div className="h-12 px-5 border-b border-line flex items-center justify-between">
        <span className="text-sm text-ink-soft">Appointment assistant</span>
        <button
          onClick={onNewChat}
          disabled={loading}
          className="text-sm text-accent hover:text-accent-hover disabled:opacity-40 transition-colors"
        >
          New chat
        </button>
      </div>

      {/* Message list */}
      <div
        ref={listRef}
        className="flex-1 overflow-y-auto px-5 py-6 space-y-4"
        role="log"
        aria-live="polite"
      >
        {hasMessages ? (
          <>
            {messages.map((msg, index) => (
              <MessageBubble key={msg.id} message={msg} index={index} />
            ))}
            {loading && <TypingIndicator />}
          </>
        ) : (
          <EmptyState onQuickAction={handleQuickAction} />
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Input area */}
      <ChatInput
        onSend={onSend}
        disabled={loading}
        onRetry={onRetry}
        error={error}
      />
    </div>
  );
}