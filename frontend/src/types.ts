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
  id: number;
  provider_id: number;
  provider_name: string;
  specialization: string;
  service_id: number;
  service_name: string;
  start_time: string;  // ISO 8601 with +05:30
  end_time: string;    // ISO 8601 with +05:30
  status: string;
}

export type ChatStep =
  | "collect_user"
  | "choose_provider"
  | "collect_date"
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
  provider_id: number | null;
  service_id: number | null;
}

export interface Message {
  id: string;
  role: "user" | "agent";
  content: string;
  timestamp: Date;
  booking?: BookingResponse | null;  // Additive: attached when a booking is confirmed
}

export interface ChatError {
  message: string;
  originalMessage: string;  // The user message that failed, for retry
  limitReached?: boolean;   // Demo allowance used up: show the limit card, not an error
  notice?: boolean;         // Soft refusal (throttle, length cap): neutral styling, not red
}