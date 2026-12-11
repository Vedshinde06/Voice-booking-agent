/**
 * Phone display helpers for the provider portal.
 */

/** Mask a phone number so only its last 4 digits show, e.g. "••••••1234". */
export function maskPhone(value: string): string {
  const digits = value.replace(/\D/g, "");
  if (digits.length <= 4) return "••••";
  return `••••••${digits.slice(-4)}`;
}
