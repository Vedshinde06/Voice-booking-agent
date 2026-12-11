/**
 * Vercel Node function: passcode-gated proxy from the provider portal to the
 * backend CRUD API, served at the fixed URL /api/provider. The backend path is
 * the `__path` query parameter. All logic lives in ./_lib/proxy.ts.
 */
import { handleProviderProxy } from "./_lib/proxy.js";

function handle(request: Request): Promise<Response> {
  return handleProviderProxy(
    request,
    {
      PROVIDER_PIN: process.env.PROVIDER_PIN,
      BACKEND_URL: process.env.BACKEND_URL,
      INTERNAL_API_KEY: process.env.INTERNAL_API_KEY,
    },
    {
      fetch: (input, init) => fetch(input, init),
      sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    }
  );
}

// GET and PATCH are proxied. Every other method also goes through the handler,
// which answers 405 with an Allow header before touching anything else.
export const GET = handle;
export const PATCH = handle;
export const POST = handle;
export const PUT = handle;
export const DELETE = handle;
export const OPTIONS = handle;
export const HEAD = handle;
