const pages = new Set(["/", "/connect", "/docs", "/worlds", "/research"]);
const utmKeys = new Set([
  "utm_source", "utm_medium", "utm_campaign", "utm_id", "utm_term", "utm_content",
  "utm_source_platform", "utm_creative_format", "utm_marketing_tactic",
]);

export const sourceLabels = {
  reddit_mcp: "Reddit · r/mcp", reddit_claudecode: "Reddit · r/ClaudeCode", reddit: "Reddit",
  finrl: "FinRL", github: "GitHub", v2ex: "V2EX", hackernews: "Hacker News", x: "X",
  linkedin: "LinkedIn", search: "Search", ai: "AI assistants", other: "Other", qa: "QA", direct: "Direct or unknown",
};
export type TrafficSource = keyof typeof sourceLabels;

export function isTrafficPage(path: string, params: URLSearchParams) {
  return pages.has(path) && Array.from(params.keys()).every(key => utmKeys.has(key));
}

export function campaignSource(params: URLSearchParams): TrafficSource | null {
  const values = params.getAll("utm_source");
  if (!values.length) return null;
  const source = values[0].toLowerCase();
  return values.length === 1 && Object.hasOwn(sourceLabels, source) ? source as TrafficSource : "other";
}

const referrerHosts = {
  finrl: ["finrl.ai", "finrl.readthedocs.io"],
  hackernews: ["news.ycombinator.com"],
  x: ["x.com", "twitter.com", "mobile.twitter.com", "t.co"],
  linkedin: ["linkedin.com", "lnkd.in"],
  search: ["google.com", "google.co.uk", "google.ca", "google.de", "google.fr", "google.co.jp",
    "google.com.hk", "bing.com", "duckduckgo.com", "search.yahoo.com", "baidu.com", "search.brave.com"],
  ai: ["chatgpt.com", "chat.openai.com", "claude.ai", "perplexity.ai", "gemini.google.com",
    "copilot.microsoft.com", "grok.com", "chat.deepseek.com"],
} satisfies Partial<Record<TrafficSource, string[]>>;

export function referrerSource(page: string, referrer: string, origin: string): TrafficSource {
  if (!referrer) return "direct";
  const url = new URL(referrer);
  if (url.origin === origin || !["https:", "http:"].includes(url.protocol)) return "direct";
  const host = url.hostname.replace(/^www\./, "");
  if (host === "github.com") {
    // Chrome often exposes only the origin after GitHub redirects a login to Connect.
    if ((page === "/connect" && url.pathname === "/") || /^\/(login|session|sessions|settings|signup|join)(\/|$)/.test(url.pathname)) return "direct";
    return "github";
  }
  if (host === "gist.github.com") return "github";
  if (host === "reddit.com" || host.endsWith(".reddit.com") || host === "redd.it") return "reddit";
  if (host === "v2ex.com" || host.endsWith(".v2ex.com")) return "v2ex";
  for (const [source, hosts] of Object.entries(referrerHosts)) {
    if (hosts.includes(host)) return source as TrafficSource;
  }
  return "other";
}
