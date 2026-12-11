/**
 * Hash routes. Kept free of DOM and React so it can be unit tested in Node.
 *
 *   "" / "#" / "#/"  -> landing page
 *   "#/book"         -> patient booking app
 *   "#/provider"     -> provider portal
 *
 * Anything unrecognised falls back to the landing page, so stale or mistyped
 * links never land on a broken screen.
 */
import { PRODUCT_NAME } from "./brand.js";

export type AppRoute = "landing" | "book" | "provider";

export const BOOK_HREF = "#/book";
export const PROVIDER_HREF = "#/provider";
export const LANDING_HREF = "#/";

export function parseRoute(hash: string): AppRoute {
  const path = hash.replace(/^#\/?/, "");
  if (path.startsWith("provider")) return "provider";
  if (path.startsWith("book")) return "book";
  return "landing";
}

export function routeTitle(route: AppRoute): string {
  switch (route) {
    case "provider":
      return `Provider Portal · ${PRODUCT_NAME}`;
    case "book":
      return `Book a visit · ${PRODUCT_NAME}`;
    default:
      return PRODUCT_NAME;
  }
}
