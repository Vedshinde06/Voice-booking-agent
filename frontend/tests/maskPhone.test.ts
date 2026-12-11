import { describe, expect, it } from "vitest";

import { maskPhone } from "../src/provider/utils/phone.js";

describe("maskPhone", () => {
  it("shows only the last 4 digits", () => {
    expect(maskPhone("9876541234")).toBe("••••••1234");
  });

  it("ignores spaces, dashes and the country code prefix", () => {
    expect(maskPhone("+91 98765-41234")).toBe("••••••1234");
  });

  it("hides very short values entirely", () => {
    expect(maskPhone("123")).toBe("••••");
    expect(maskPhone("")).toBe("••••");
  });
});
