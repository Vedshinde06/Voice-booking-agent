/**
 * Builds provider API URLs.
 *
 * Development: `/provider-api/<path>?<query>` through the Vite proxy.
 * Production: the single Vercel function `/api/provider`, with the backend
 * path in `__path` and the original query parameters after it:
 * `/api/provider?__path=appointments/3&limit=1000`.
 *
 * Kept free of DOM and Vite globals so it can be unit tested in Node.
 */
export const DEV_API_BASE = "/provider-api";
export const PROD_API_ENDPOINT = "/api/provider";

/** `path` starts with "/" and may carry a query string, e.g. "/users?limit=1000". */
export function buildProviderUrl(path: string, prod: boolean): string {
  if (!prod) {
    return `${DEV_API_BASE}${path}`;
  }

  const queryStart = path.indexOf("?");
  const pathPart = queryStart === -1 ? path : path.slice(0, queryStart);
  const query = queryStart === -1 ? "" : path.slice(queryStart + 1);

  const target = encodeURIComponent(pathPart.replace(/^\/+/, "")).replace(/%2F/gi, "/");
  return `${PROD_API_ENDPOINT}?__path=${target}${query ? `&${query}` : ""}`;
}
