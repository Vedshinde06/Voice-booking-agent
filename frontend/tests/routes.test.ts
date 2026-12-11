import { describe, expect, it } from "vitest";

import { PRODUCT_NAME } from "../src/brand.js";
import { BOOK_HREF, PROVIDER_HREF, parseRoute, routeTitle } from "../src/routes.js";

describe("hash routing", () => {
  it("shows the landing page for an empty hash", () => {
    expect(parseRoute("")).toBe("landing");
    expect(parseRoute("#")).toBe("landing");
  });

  it("shows the landing page for #/", () => {
    expect(parseRoute("#/")).toBe("landing");
  });

  it("shows the booking app for #/book", () => {
    expect(parseRoute("#/book")).toBe("book");
    expect(parseRoute("#book")).toBe("book");
  });

  it("shows the provider portal for #/provider", () => {
    expect(parseRoute("#/provider")).toBe("provider");
    expect(parseRoute("#provider")).toBe("provider");
  });

  it("falls back to the landing page for unknown hashes", () => {
    expect(parseRoute("#/nope")).toBe("landing");
    expect(parseRoute("#/chat")).toBe("landing");
  });

  it("link constants resolve to their own routes", () => {
    expect(parseRoute(BOOK_HREF)).toBe("book");
    expect(parseRoute(PROVIDER_HREF)).toBe("provider");
  });

  it("uses the product name in every page title", () => {
    expect(routeTitle("landing")).toBe(PRODUCT_NAME);
    expect(routeTitle("book")).toBe(`Book a visit · ${PRODUCT_NAME}`);
    expect(routeTitle("provider")).toBe(`Provider Portal · ${PRODUCT_NAME}`);
  });
});
