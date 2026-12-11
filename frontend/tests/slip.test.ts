import { describe, expect, it } from "vitest";

import { slipReferenceLabel } from "../src/components/slip.js";

describe("appointment slip reference line", () => {
  it("shows the reference for a real booking id", () => {
    expect(slipReferenceLabel(42)).toBe("Reference 42");
    expect(slipReferenceLabel(1)).toBe("Reference 1");
  });

  it("shows nothing for id 0, so the sample slip has no stray 0", () => {
    expect(slipReferenceLabel(0)).toBeNull();
  });

  it("shows nothing when the id is missing", () => {
    expect(slipReferenceLabel(null)).toBeNull();
    expect(slipReferenceLabel(undefined)).toBeNull();
  });
});
