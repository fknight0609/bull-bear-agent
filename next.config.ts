import type { NextConfig } from "next";

// The Python API (api/index.py) runs as a Vercel function next to the Next.js pages.
// Locally it runs under uvicorn on port 8000, so the same paths are proxied there.
const api = process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "";

const nextConfig: NextConfig = {
  turbopack: { root: __dirname },
  async rewrites() {
    return [
      { source: "/health", destination: api ? `${api}/health` : "/api/" },
      { source: "/api/:path*", destination: api ? `${api}/api/:path*` : "/api/" },
    ];
  },
  async redirects() {
    return [{ source: "/home", destination: "/", permanent: false }];
  },
};

export default nextConfig;
