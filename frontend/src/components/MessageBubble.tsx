/**
 * Single message bubble — user or assistant.
 */

import ReactMarkdown from "react-markdown";
import { cn } from "@/lib/utils";
import type { Message } from "../types";

interface MessageBubbleProps {
  message: Message;
  index?: number;
}

export function MessageBubble({ message, index = 0 }: MessageBubbleProps) {
  const isUser = message.role === "user";

  return (
    <div
      className={cn("flex w-full animate-in", isUser ? "justify-end" : "justify-start")}
      style={{ animationDelay: `${Math.min(index * 40, 200)}ms` }}
      role="log"
      aria-live="polite"
    >
      <div className={cn("max-w-[80%] rounded-2xl px-4 py-2.5 text-[15px] whitespace-pre-wrap", isUser ? "ml-auto rounded-br-md bg-accent text-white" : "mr-auto rounded-bl-md bg-muted text-ink")}>
        {isUser ? (
          <p>{message.content}</p>
        ) : (
          <div className="prose-custom">
            <ReactMarkdown>{message.content}</ReactMarkdown>
          </div>
        )}
      </div>
    </div>
  );
}