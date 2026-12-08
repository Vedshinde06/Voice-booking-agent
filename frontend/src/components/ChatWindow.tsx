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

function TypingIndicator() {
  return (
    <div className="flex items-center gap-1.5 px-4 py-2.5" aria-label="Assistant is typing">
      <span className="w-1.5 h-1.5 rounded-full bg-accent animate-typing-dots" />
      <span className="w-1.5 h-1.5 rounded-full bg-accent animate-typing-dots" />
      <span className="w-1.5 h-1.5 rounded-full bg-accent animate-typing-dots" />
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

  return (
    <div className="flex flex-col h-full">
      {/* Top row */}
      <div className="h-12 px-6 border-b border-line flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-accent" aria-hidden="true" />
          <span className="text-sm font-medium text-ink">Assistant</span>
        </div>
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
        className="flex-1 overflow-y-auto px-6 py-6"
        role="log"
        aria-live="polite"
      >
        <div className="max-w-[640px] mx-auto space-y-6">
          {messages.map((msg, index) => (
            <MessageBubble key={msg.id} message={msg} index={index} />
          ))}
          {loading && <TypingIndicator />}
        </div>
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