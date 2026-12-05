/**
 * Chat API types - matching the verified backend responses.
 */

export interface TimeSlot {
  start_time: string;  // HH:MM format
  end_time: string;    // HH:MM format
}

export interface AvailabilityResponse {
  provider_id: number;
  service_id: number;
  check_date: string;  // YYYY-MM-DD
  timezone: string;
  slots: TimeSlot[];
}

export interface BookingResponse {
  appointment_id: number;
  user_id: number;
  provider_id: number;
  service_id: number;
  start_time: string;  // ISO datetime
  end_time: string;    // ISO datetime
  status: string;
  notes: string | null;
  created_at: string;  // ISO datetime
}

export type ChatStep =
  | "collect_info"
  | "offer_slots"
  | "await_confirmation"
  | "completed"
  | "error";

export interface ChatRequest {
  message: string;
  session_id: string;
  user_id?: number;
  provider_id?: number;
  service_id?: number;
}

export interface ChatResponse {
  response: string;
  step: ChatStep;
  slots: TimeSlot[];
  booking: BookingResponse | null;
  selected_slot: TimeSlot | null;
  availability: AvailabilityResponse | null;
}

export interface Message {
  id: string;
  role: "user" | "agent";
  content: string;
  timestamp: Date;
}

export interface ChatError {
  message: string;
  originalMessage: string;  // The user message that failed, for retry
}