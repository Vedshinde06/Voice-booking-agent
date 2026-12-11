/**
 * Pure helpers for the appointment slip, kept free of React so they can be
 * unit tested in Node.
 */

/**
 * The slip's reference line, or null when there is no real booking id.
 * Real ids start at 1; a missing id or 0 (used by sample slips) shows nothing.
 */
export function slipReferenceLabel(id: number | null | undefined): string | null {
  return typeof id === "number" && id > 0 ? `Reference ${id}` : null;
}
