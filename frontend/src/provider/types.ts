/**
 * Provider portal types, mirroring the backend response schemas.
 */

export type AppointmentStatus =
  | "pending"
  | "confirmed"
  | "cancelled"
  | "completed";

export interface Provider {
  id: number;
  name: string;
  specialization: string;
  email: string;
  is_active: boolean;
  created_at: string;
}

export interface Patient {
  id: number;
  name: string;
  email: string | null;
  phone: string;
  created_at: string;
}

export interface Service {
  id: number;
  provider_id: number;
  name: string;
  duration_minutes: number;
  price: number;
}

export interface Appointment {
  id: number;
  user_id: number;
  provider_id: number;
  service_id: number;
  start_time: string;
  end_time: string;
  status: AppointmentStatus;
  created_at: string;
}

/** Appointment joined with the reference data needed to render it. */
export interface AppointmentView extends Appointment {
  patient: Patient | null;
  provider: Provider | null;
  service: Service | null;
}

export type StatusFilter = "all" | AppointmentStatus;

export type DateScope = "all" | "today" | "upcoming" | "past";

export type ProviderSelection = "all" | number;
