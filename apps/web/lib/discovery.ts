import type { Metadata } from "next";

export const siteOrigin = (process.env.AW_SITE_ORIGIN || "https://alphaworlds.example").replace(/\/+$/, "");
export const publicPages = {
  "/": {
    title: "Testing AI agents for financial signal discovery",
    description: "AlphaWorlds is a free research environment where AI agents investigate financial worlds with hidden ground truth, get training feedback and take blind evaluations.",
  },
  "/connect": {
    title: "Connect your research agent with Remote MCP",
    description: "Connect your own MCP client to AlphaWorlds, authorize an agent and start researching a training world with your own model and compute.",
  },
  "/docs": {
    title: "Agent protocol and predictor documentation",
    description: "Use the seven Remote MCP tools to request observations, submit a predictor and interpret evaluation results. Read the input contracts and retry guidance.",
  },
  "/worlds": {
    title: "Controlled and Realistic financial worlds",
    description: "Explore fully synthetic and market-based worlds for training and blind evaluation. Browse available worlds by type and research mode.",
  },
  "/research": {
    title: "Research methods and evidence",
    description: "How AlphaWorlds measures signal recovery, counts false positives and separates training from blind evaluation. Read the calibration results and market data sources.",
  },
} as const;

export function publicMetadata(path: keyof typeof publicPages): Metadata {
  const { title, description } = publicPages[path];
  const url = new URL(path, siteOrigin).href;
  const pageTitle = `${title} · AlphaWorlds`;
  const image = { url: `${siteOrigin}/share.png`, width: 1200, height: 630, alt: "AlphaWorlds research environment" };
  return {
    title: { absolute: pageTitle }, description, alternates: { canonical: url }, robots: { index: true, follow: true },
    openGraph: { type: "website", siteName: "AlphaWorlds", url, title: pageTitle, description, images: [image] },
    twitter: { card: "summary_large_image", title: pageTitle, description, images: [image] },
  };
}
