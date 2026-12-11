/**
 * Chat state and logic hook.
 */
import { useState, useCallback, useRef, useEffect } from "react";
import { sendMessage } from "../api/chat";
import { describeFailure } from "../lib/apiErrors";
import type { Message, ChatError, ChatStep } from "../types";

function getInitialSessionId(): string {
  const stored = localStorage.getItem("booking_session_id");
  if (stored) return stored;
  const newId = crypto.randomUUID();
  localStorage.setItem("booking_session_id", newId);
  return newId;
}

export function useChat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ChatError | null>(null);
  const [currentStep, setCurrentStep] = useState<ChatStep>("collect_user");
  const sessionIdRef = useRef<string>(getInitialSessionId());
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom when messages change
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Add initial greeting message on first load
  useEffect(() => {
    if (messages.length === 0) {
      const greeting: Message = {
        id: crypto.randomUUID(),
        role: "agent",
        content:
          "Hi! I can help you book an appointment. To start, what's your name and phone number?",
        timestamp: new Date(),
      };
      setMessages([greeting]);
    }
  }, []);

  const send = useCallback(
    async (message: string) => {
      if (loading || !message.trim()) return;

      const userMessage: Message = {
        id: crypto.randomUUID(),
        role: "user",
        content: message.trim(),
        timestamp: new Date(),
      };

      setMessages((prev) => [...prev, userMessage]);
      setLoading(true);
      setError(null);

      try {
        const response = await sendMessage(message.trim(), sessionIdRef.current);

        // Update step from response
        if (response.step) {
          setCurrentStep(response.step);
        }

        const agentMessage: Message = {
          id: crypto.randomUUID(),
          role: "agent",
          content: response.response,
          timestamp: new Date(),
          booking: response.booking ?? undefined,
        };

        setMessages((prev) => [...prev, agentMessage]);
      } catch (err) {
        const view = describeFailure(err);
        setError({
          message: view.kind === "limit" ? "" : view.message,
          originalMessage: message.trim(),
          limitReached: view.kind === "limit",
          notice: view.kind === "notice",
        });
      } finally {
        setLoading(false);
      }
    },
    [loading]
  );

  const retry = useCallback(async () => {
    if (!error || loading) return;
    const message = error.originalMessage;
    setError(null);
    await send(message);
  }, [error, loading, send]);

  const reset = useCallback(() => {
    // Generate new session ID
    const newSessionId = crypto.randomUUID();
    sessionIdRef.current = newSessionId;
    localStorage.setItem("booking_session_id", newSessionId);

    // Reset messages with greeting
    const greeting: Message = {
      id: crypto.randomUUID(),
      role: "agent",
      content:
        "Hi! I can help you book an appointment. What would you like to book?",
      timestamp: new Date(),
    };
    setMessages([greeting]);
    setError(null);
    setLoading(false);
    setCurrentStep("collect_user");
  }, []);

  return {
    messages,
    loading,
    error,
    send,
    retry,
    reset,
    sessionId: sessionIdRef.current,
    currentStep,
  };
}