/**
 * Minimal hash router. Keeps the landing page, patient app and provider
 * portal in one bundle without adding a routing dependency.
 */
import { useEffect, useState } from "react";
import { parseRoute, routeTitle, type AppRoute } from "../routes";

export type { AppRoute };

export function useHashRoute(): AppRoute {
  const [route, setRoute] = useState<AppRoute>(() => parseRoute(window.location.hash));

  useEffect(() => {
    const handleHashChange = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  useEffect(() => {
    document.title = routeTitle(route);
  }, [route]);

  return route;
}
