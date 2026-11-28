import type { NextConfig } from "next";

// The browser only talks to this app. `/api/*` is forwarded to FastAPI, so the admin cookie is
// first-party (same origin) even when the web and the API are deployed on different hosts.
const API_URL = process.env.API_URL ?? "http://localhost:8000";

const config: NextConfig = {
  output: "standalone",
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/:path*` }];
  },
};

export default config;
