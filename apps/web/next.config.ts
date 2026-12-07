import { PHASE_DEVELOPMENT_SERVER } from "next/constants";
import type { NextConfig } from "next";

export default function config(phase: string): NextConfig {
  const dev = phase === PHASE_DEVELOPMENT_SERVER;
  const apiOrigin = dev ? process.env.INTERNAL_API_URL?.replace(/\/$/, "") : undefined;
  return {
    output: "standalone",
    poweredByHeader: false,
    // Keep route-specific metadata in the document head for every HTML reader.
    htmlLimitedBots: /.*/,
    experimental: { cpus: 2 },
    async rewrites() {
      if (!apiOrigin) return [];
      return [
        "/internal/:path*", "/downloads/:path*", "/mcp",
        "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-authorization-server",
        "/authorize", "/token", "/register", "/revoke", "/oauth/consent",
      ].map(source => ({ source, destination: `${apiOrigin}${source}` }));
    },
    async headers() {
      const csp = [
        "default-src 'self'",
        `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
      ].join("; ");
      return [{
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: csp },
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Content-Type-Options", value: "nosniff" },
        ],
      }];
    },
  };
}
