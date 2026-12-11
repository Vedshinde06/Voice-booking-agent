/**
 * Chat input — textarea, send button, error banner.
 */
import { useRef, useCallback, type KeyboardEvent, type FormEvent, type ChangeEvent } from "react";
import { cn } from "@/lib/utils";
import { LimitReachedCard } from "./LimitReachedCard";
import type { ChatError } from "../types";

interface ChatInputProps {
  onSend: (message: string) => void;
  disabled: boolean;
  onRetry?: () => void;
  error?: ChatError | null;
}

export function ChatInput({ onSend, disabled, onRetry, error }: ChatInputProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const handleSubmit = useCallback(
    (e: FormEvent) => {
      e.preventDefault();
      const textarea = textareaRef.current;
      if (!textarea || disabled) return;
      const value = textarea.value.trim();
      if (!value) return;
      onSend(value);
      textarea.value = "";
      textarea.style.height = "auto";
    },
    [onSend, disabled]
  );

  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        const textarea = e.currentTarget;
        const value = textarea.value.trim();
        if (value && !disabled) {
          onSend(value);
          textarea.value = "";
          textarea.style.height = "auto";
        }
      }
    },
    [onSend, disabled]
  );

  const handleInput = useCallback((e: ChangeEvent<HTMLTextAreaElement>) => {
    const textarea = e.currentTarget;
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 160)}px`;
  }, []);

  return (
    <div className="border-t border-line px-6 py-4">
      <div className="max-w-[640px] mx-auto">
        {error?.limitReached && <LimitReachedCard className="mb-3" />}

        {error && !error.limitReached && onRetry && (
          <div
            className={cn(
              "mb-3 flex items-center justify-between gap-3 rounded-lg text-sm px-3 py-2",
              error.notice
                ? "border border-line bg-muted text-ink"
                : "bg-danger-soft text-danger"
            )}
            role={error.notice ? "status" : "alert"}
          >
            <span>{error.message}</span>
            <button
              type="button"
              onClick={onRetry}
              className="font-medium underline hover:no-underline"
            >
              Retry
            </button>
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex flex-col gap-3">
          <div
            className={cn(
              "rounded-xl border px-4 py-3 focus-within:border-accent transition-colors",
              "bg-surface border-line"
            )}
          >
            <textarea
              ref={textareaRef}
              className={cn(
                "w-full resize-none bg-transparent outline-none text-[16px] placeholder:text-ink-soft",
                "focus:ring-0"
              )}
              placeholder="Type a message"
              disabled={disabled}
              onKeyDown={handleKeyDown}
              onChange={handleInput}
              rows={1}
              aria-label="Chat message"
              style={{ maxHeight: "160px" }}
            />
          </div>

          <div className="flex items-center justify-between">
            <button
              type="submit"
              disabled={disabled}
              className={cn(
                "h-9 px-4 rounded-lg text-sm font-medium transition-colors",
                disabled
                  ? "bg-line text-ink-soft cursor-wait"
                  : "bg-accent text-white hover:bg-accent-hover"
              )}
            >
              Send
            </button>
            <p className="text-xs text-ink-soft">
              Enter to send. Shift+Enter for a new line.
            </p>
          </div>
        </form>
      </div>
    </div>
  );
}