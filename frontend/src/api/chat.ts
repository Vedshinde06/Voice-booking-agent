/**
 * API client for the chat endpoint.
 */
import type { ChatRequest, ChatResponse } from "../types";
import { API_BASE } from "../config";
import { apiErrorFromResponse } from "../lib/apiErrors";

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
    throw await apiErrorFromResponse(response);
  }

  return response.json();
}