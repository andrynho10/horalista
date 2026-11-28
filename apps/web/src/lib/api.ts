import createClient from "openapi-fetch";

import type { components, paths } from "./api-schema";

// Typed client generated from FastAPI's OpenAPI schema. Same origin: /api is proxied to the API
// (next.config.ts), so the admin session cookie is sent automatically.
export const api = createClient<paths>({ baseUrl: "/api" });

export type Esquemas = components["schemas"];

/** FastAPI errors come as {"detail": "..."} (or a list for validation errors). */
export function mensajeError(error: unknown, porDefecto = "Algo salió mal."): string {
  if (error && typeof error === "object" && "detail" in error) {
    const detalle = (error as { detail: unknown }).detail;
    if (typeof detalle === "string") return detalle;
  }
  return porDefecto;
}
