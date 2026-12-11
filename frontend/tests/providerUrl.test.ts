import { describe, expect, it } from "vitest";

import { buildProviderUrl } from "../src/provider/url.js";

describe("portal client URLs", () => {
  describe("production (PROD true)", () => {
    const PROD = true;

    it("puts the path in __path and keeps the query", () => {
      expect(buildProviderUrl("/appointments?limit=1000", PROD)).toBe(
        "/api/provider?__path=appointments&limit=1000"
      );
      expect(buildProviderUrl("/providers?active_only=true&limit=1000", PROD)).toBe(
        "/api/provider?__path=providers&active_only=true&limit=1000"
      );
    });

    it("handles a multi-segment path without a query", () => {
      expect(buildProviderUrl("/appointments/3", PROD)).toBe("/api/provider?__path=appointments/3");
    });
  });

  describe("development (PROD false)", () => {
    it("keeps the Vite proxy URL unchanged", () => {
      expect(buildProviderUrl("/appointments/3", false)).toBe("/provider-api/appointments/3");
      expect(buildProviderUrl("/users?limit=1000", false)).toBe("/provider-api/users?limit=1000");
    });
  });
});
