/**
 * The four booking steps shown in the chat progress sheet. Shared with the
 * landing page so both always describe the same flow.
 */
export const PROGRESS_STEPS = [
  { key: "collect_user", label: "Your details" },
  { key: "choose_provider", label: "Choose a doctor" },
  { key: "collect_date", label: "Pick a day and time" },
  { key: "await_confirmation", label: "Confirm" },
] as const;
