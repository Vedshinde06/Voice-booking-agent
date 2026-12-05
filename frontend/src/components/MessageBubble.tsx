/**
 * Single message bubble component - SaaS-grade with actions.
 */
import React from "react";
import ReactMarkdown from "react-markdown";
import { cn } from "@/lib/utils";
import { Bot, Copy, Check } from "lucide-react";
import type { Message } from "../types";

interface MessageBubbleProps {
  message: Message;
  index?: number;
  onCopy: () => void;
  onRetry?: () => void;
  loading?: boolean;
}

export function MessageBubble({ message, index = 0, onCopy, onRetry, loading }: MessageBubbleProps) {
  const isUser = message.role === "user";
  const [copied, setCopied] = React.useState(false);

  // Stagger delay based on index
  const staggerDelay = Math.min(index * 40, 200);

  const handleCopy = () => {
    onCopy();
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div
      className={`flex w-full animate-in ${isUser ? "justify-end" : "justify-start"}`}
      style={{ animationDelay: `${staggerDelay}ms` }}
      role="log"
      aria-live="polite"
    >
      <div className="flex max-w-[80%] lg:max-w-[70%] flex-col gap-1.5">
        <div
          className={cn(
            "relative rounded-2xl px-5 py-3 shadow-sm transition-all duration-200 group",
            isUser
              ? "rounded-br-lg bg-primary text-primary-foreground shadow-[0_4px_20px_rgba(234,88,12,0.25)]"
              : "rounded-bl-lg bg-white border border-border text-foreground shadow-sm"
          )}
        >
          {/* Message content */}
          <div className={cn("pr-10", isUser ? "" : "pr-10")}>
            {isUser ? (
              <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                {message.content}
              </p>
            ) : (
              <div className="prose-custom text-sm">
                <ReactMarkdown>{message.content}</ReactMarkdown>
              </div>
            )}
          </div>

          {/* Time stamp + Actions */}
          <div className="absolute bottom-1.5 right-2 flex items-center gap-1">
            <time className={cn(
              "text-[10px] font-mono opacity-60 hover:opacity-100 transition-opacity",
              isUser ? "text-primary-foreground/60" : "text-muted-foreground"
            )}>
              {message.timestamp.toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
              })}
            </time>

            {/* Agent message actions */}
            {!isUser && (
              <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity duration-200">
                <button
                  onClick={handleCopy}
                  className="h-6 w-6 rounded-lg hover:bg-primary/10 text-primary/70 hover:text-primary flex items-center justify-center transition-colors"
                  aria-label={copied ? "Copied!" : "Copy message"}
                >
                  {copied ? (
                    <Check className="h-3.5 w-3.5 text-emerald-500" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                </button>
                {onRetry && (
                  <button
                    onClick={onRetry}
                    disabled={loading}
                    className="h-6 w-6 rounded-lg hover:bg-muted text-muted-foreground/70 hover:text-foreground flex items-center justify-center transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                    aria-label="Regenerate response"
                  >
                    <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                    </svg>
                  </button>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Avatar indicator for agent messages */}
        {!isUser && (
          <div className="flex items-end gap-1.5 pl-1 -ml-1 opacity-0 group-hover:opacity-100 transition-opacity duration-200">
            <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary/10">
              <Bot className="h-3.5 w-3.5 text-primary" />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}