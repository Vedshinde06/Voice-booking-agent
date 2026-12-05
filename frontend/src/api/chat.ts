/**
 * API client for the chat endpoint.
 */
import type { ChatRequest, ChatResponse } from "../types";
import { API_BASE } from "../config";

export async function sendMessage(
  message: string,
  sessionId: string
): Promise<ChatResponse> {
  const request: ChatRequest = {
    message,
    session_id: sessionId,
    // user_id is optional and ignored by the backend in the new flow
  };

  const response = await fetch(`${API_BASE}/agent/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(request),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    // FastAPI HTTPException returns detail as string; validation errors return array of {msg}
    const detail = typeof errorData.detail === "string"
      ? errorData.detail
      : errorData.detail?.[0]?.msg || response.statusText;
    throw new Error(`Request failed (${response.status}): ${detail}`);
  }

  return response.json();
}