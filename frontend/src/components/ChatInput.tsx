/**
 * Chat input component - Editorial style.
 */
import { useRef, useCallback, type KeyboardEvent, type FormEvent, type ChangeEvent } from "react";
import { Send, RotateCcw, AlertCircle } from "lucide-react";
import { cn } from "@/lib/utils";

interface ChatInputProps {
  onSend: (message: string) => void;
  disabled: boolean;
  onRetry?: () => void;
  error?: { message: string; originalMessage: string } | null;
}

export function ChatInput({
  onSend,
  disabled,
  onRetry,
  error,
}: ChatInputProps) {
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
    <div className="border-t border-border bg-background/80 backdrop-blur-xl px-4 lg:px-6 py-4">
      {error && onRetry && (
        <div className="mb-4 flex items-start gap-3 rounded-xl bg-red-500/8 border border-red-500/15 p-4 animate-in stagger-1" role="alert">
          <AlertCircle className="h-5 w-5 text-red-500 shrink-0 mt-0.5" />
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium text-red-600">Failed to send</p>
            <p className="text-sm text-red-500 mt-0.5">{error.message}</p>
          </div>
          <button
            type="button"
            onClick={onRetry}
            className="flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-red-500/10 border border-red-500/20 px-3 text-sm font-medium text-red-600 hover:bg-red-500/20 transition-colors"
          >
            <RotateCcw className="h-4 w-4" />
            Retry
          </button>
        </div>
      )}

      <form onSubmit={handleSubmit} className="flex items-end gap-3">
        <div className="flex-1 relative">
          <textarea
            ref={textareaRef}
            className="
              w-full min-h-[52px] max-h-[160px] resize-none rounded-2xl
              border border-border bg-white px-5 py-4 text-base text-foreground
              placeholder:text-muted-foreground/60
              focus:border-primary focus:outline-none focus:ring-4 focus:ring-primary/15
              transition-all duration-200
              disabled:bg-muted/50 disabled:text-muted-foreground disabled:cursor-not-allowed
              disabled:focus:ring-0 disabled:focus:border-border
            "
            placeholder="Type a message…  (Shift+Enter for new line)"
            disabled={disabled}
            onKeyDown={handleKeyDown}
            onChange={handleInput}
            rows={1}
            aria-label="Chat message"
          />
          {/* Character count hint */}
          <div className="absolute bottom-2 right-3 text-[10px] text-muted-foreground/50 pointer-events-none">
            Shift+Enter = new line
          </div>
        </div>

        <button
          type="submit"
          disabled={disabled}
          aria-label="Send message"
          className={cn(
            'shrink-0 flex h-12 w-12 items-center justify-center rounded-2xl',
            'transition-all duration-200',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2',
            disabled
              ? 'bg-muted text-muted-foreground cursor-wait opacity-50'
              : 'bg-primary text-primary-foreground hover:shadow-[0_6px_20px_rgba(234,88,12,0.35)] hover:-translate-y-0.5 active:scale-[0.96]'
          )}
        >
          <Send className="h-5 w-5" aria-hidden="true" />
        </button>
      </form>
    </div>
  );
}