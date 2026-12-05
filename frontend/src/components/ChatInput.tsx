/**
 * Chat input — textarea, send button, error banner.
 */
import { useRef, useCallback, type KeyboardEvent, type FormEvent, type ChangeEvent } from "react";
import { cn } from "@/lib/utils";

interface ChatInputProps {
  onSend: (message: string) => void;
  disabled: boolean;
  onRetry?: () => void;
  error?: { message: string; originalMessage: string } | null;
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
    <div className="border-t border-line p-4">
      {error && onRetry && (
        <div className="mb-3 flex items-center justify-between rounded-xl bg-danger-soft text-danger text-sm px-3 py-2" role="alert">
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

      <form onSubmit={handleSubmit} className="flex items-end gap-2">
        <div className="flex-1 relative">
          <textarea
            ref={textareaRef}
            className={cn(
              "flex-1 resize-none bg-transparent outline-none text-[15px] placeholder:text-ink-soft",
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

        <button
          type="submit"
          disabled={disabled}
          aria-label="Send"
          className={cn(
            "shrink-0 h-9 w-9 rounded-full flex items-center justify-center transition-colors",
            disabled
              ? "bg-line text-ink-soft cursor-wait"
              : "bg-accent text-white hover:bg-accent-hover"
          )}
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth={2.5}
            strokeLinecap="round"
            strokeLinejoin="round"
            className="w-5 h-5 -ml-0.5"
            aria-hidden="true"
          >
            <path d="M22 2L11 13" />
            <path d="M22 2l-7 20-4-9-9-4 20-7z" />
          </svg>
        </button>
      </form>
    </div>
  );
}