/**
 * Minimal hash router. Keeps the patient app and provider portal in one
 * bundle without adding a routing dependency.
 */
import { useEffect, useState } from "react";

export type AppRoute = "patient" | "provider";

function parseHash(): AppRoute {
  const path = window.location.hash.replace(/^#\/?/, "");
  return path.startsWith("provider") ? "provider" : "patient";
}

export function useHashRoute(): AppRoute {
  const [route, setRoute] = useState<AppRoute>(parseHash);

  useEffect(() => {
    const handleHashChange = () => setRoute(parseHash());
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  useEffect(() => {
    document.title =
      route === "provider"
        ? "Provider Portal · Booking Assistant"
        : "Booking Assistant";
  }, [route]);

  return route;
}
