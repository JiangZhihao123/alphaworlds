import { expect, test } from "../../apps/web/playwright";

const origin = (process.env.AW_SITE_ORIGIN || "https://alphaworlds.example").replace(/\/+$/, "");
const paths = ["/", "/connect", "/docs", "/research", "/worlds"];
const canonicalUrls = paths.map((path) => origin + path);

// Read the same server-rendered page as a client with no script execution.
test.use({ javaScriptEnabled: false });

test("public HTML, social cards and research sources agree with the sitemap", async ({ page, request }) => {
  const sitemap = await request.get("/sitemap.xml");
  expect(sitemap.ok()).toBeTruthy();
  expect(sitemap.headers()["content-type"]).toContain("xml");
  const urls = await page.evaluate((xml) => {
    const doc = new DOMParser().parseFromString(xml, "application/xml");
    return Array.from(doc.getElementsByTagNameNS("http://www.sitemaps.org/schemas/sitemap/0.9", "loc"), el => el.textContent);
  }, await sitemap.text());
  expect(urls.sort()).toEqual([...canonicalUrls].sort());

  const titles = new Set<string>();
  const descriptions = new Set<string>();
  for (const path of paths) {
    const response = await page.goto(path);
    expect(response?.status()).toBe(200);
    const title = await page.title();
    titles.add(title);
    const description = await page.locator('head meta[name="description"]').getAttribute("content");
    expect(description).toBeTruthy();
    descriptions.add(description!);
    await expect(page.locator('head link[rel="canonical"]')).toHaveAttribute("href", origin + path);
    await expect(page.locator('head meta[name="robots"]')).toHaveAttribute("content", "index, follow");
    await expect(page.locator('head meta[property="og:url"]')).toHaveAttribute("content", origin + path);
    await expect(page.locator('head meta[property="og:title"]')).toHaveAttribute("content", title);
    await expect(page.locator('head meta[name="twitter:description"]')).toHaveAttribute("content", description!);
    await expect(page.locator('head meta[property="og:image"]')).toHaveAttribute("content", origin + "/share.png");
  }
  expect(titles.size).toBe(paths.length);
  expect(descriptions.size).toBe(paths.length);
  const image = await request.get("/share.png");
  expect(image.ok()).toBeTruthy();
  expect(image.headers()["content-type"]).toBe("image/png");

  await page.goto("/");
  const website = JSON.parse(await page.locator('script[type="application/ld+json"]').innerText());
  expect(website).toMatchObject({ "@type": "WebSite", name: "AlphaWorlds", url: origin + "/" });
  await page.locator("main").getByRole("link", { name: /Research methods/ }).click();
  await expect(page.locator("table")).toContainText("16 / 256");
  await expect(page.getByRole("link", { name: "Original Zenodo dataset" })).toHaveAttribute("href", "https://zenodo.org/records/17302324");
  await expect(page.getByRole("link", { name: "CC BY 4.0 license" })).toHaveAttribute("href", "https://creativecommons.org/licenses/by/4.0/");
});

test("private pages, research filters and unavailable records have no public canonical", async ({ page }) => {
  for (const path of ["/agents", "/admin", "/settings", "/community", "/community?kind=activity", "/terms", "/privacy",
    "/connect?agent=example", "/connect?credential_cursor=example", "/worlds?mode=training", "/worlds?cursor=example",
    "/community/not-a-uuid", "/profiles/unknown-seo-test-profile", "/worlds/not-a-uuid", "/unknown-seo-test-path"]) {
    const response = await page.goto(path);
    if (path.includes("unknown-seo-test") || path.includes("not-a-uuid")) expect(response?.status()).toBe(404);
    expect(await page.locator('head meta[name="robots"]').evaluateAll(tags =>
      tags.some(tag => tag.getAttribute("content")?.includes("noindex")))).toBe(true);
    await expect(page.locator('link[rel="canonical"], meta[property="og:url"], script[type="application/ld+json"]')).toHaveCount(0);
  }
});

test("reading index and robots publish only intended discovery links", async ({ request }) => {
  const index = await request.get("/llms.txt");
  expect(index.headers()["content-type"]).toContain("text/plain");
  const links = Array.from((await index.text()).matchAll(/\]\(([^)]+)\)/g), match => match[1]);
  expect(links.sort()).toEqual([...canonicalUrls].sort());
  const robotsResponse = await request.get("/robots.txt");
  expect(robotsResponse.ok()).toBeTruthy();
  const robots = await robotsResponse.text();
  // The staging gateway overrides this route and applies noindex to every response.
  if (new URL(robotsResponse.url()).origin !== origin && robotsResponse.headers()["x-robots-tag"]?.includes("noindex")) {
    expect(robots.trim()).toMatch(/^User-agent: \*\s+Disallow: \/$/i);
    return;
  }
  expect(robots).toMatch(/^User-Agent: \*$/im);
  expect(robots).toContain(`Sitemap: ${origin}/sitemap.xml`);
  for (const prefix of ["/internal", "/downloads", "/mcp", "/oauth", "/revoke"]) expect(robots).toContain(`Disallow: ${prefix}`);
});
