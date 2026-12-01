import { NextResponse, type NextRequest } from "next/server";

// Header names shared with apps/api/src/horalista/limites.py.
export const HEADER_SECRETO = "x-horalista-proxy";
export const HEADER_IP = "x-horalista-ip";

/**
 * Headers for the request forwarded to the API (/api/* rewrite). The API only sees this
 * server's address, so the visitor's IP travels in a header, together with a secret that
 * proves it was set here and not by the visitor. Without PROXY_SECRET (local development)
 * nothing is added and the API counts by the address it sees.
 */
export function cabecerasHaciaApi(entrantes: Headers, secreto: string | undefined): Headers {
  const salientes = new Headers(entrantes);
  // Never forward what the visitor sent under these names.
  salientes.delete(HEADER_SECRETO);
  salientes.delete(HEADER_IP);
  // On Vercel, x-forwarded-for is set by the platform: its first entry is the visitor.
  const ip = entrantes.get("x-forwarded-for")?.split(",")[0]?.trim();
  if (secreto && ip) {
    salientes.set(HEADER_SECRETO, secreto);
    salientes.set(HEADER_IP, ip);
  }
  return salientes;
}

export function proxy(request: NextRequest) {
  return NextResponse.next({
    // `request.headers` (not `headers`): these go upstream to the API, never to the browser.
    request: { headers: cabecerasHaciaApi(request.headers, process.env.PROXY_SECRET) },
  });
}

export const config = { matcher: "/api/:path*" };
