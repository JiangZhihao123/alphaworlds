import type { MetadataRoute } from "next";
import { siteOrigin } from "@/lib/discovery";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      disallow: ["/internal", "/mcp", "/downloads", "/health", "/.well-known/", "/oauth", "/authorize", "/token", "/register", "/revoke"],
    },
    sitemap: `${siteOrigin}/sitemap.xml`,
  };
}
