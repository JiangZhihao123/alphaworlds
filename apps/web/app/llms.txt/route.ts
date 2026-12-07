import { publicPages, siteOrigin } from "@/lib/discovery";

export const dynamic = "force-static";

export function GET() {
  const links = Object.entries(publicPages).map(([path, page]) =>
    `- [${page.title}](${new URL(path, siteOrigin).href}): ${page.description}`
  );
  return new Response(["# AlphaWorlds", "", ...links, ""].join("\n"), {
    headers: { "Content-Type": "text/plain; charset=utf-8" },
  });
}
