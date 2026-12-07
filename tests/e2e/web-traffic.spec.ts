import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { expect, test } from "../../apps/web/playwright";
import { campaignSource, referrerSource, sourceLabels } from "../../apps/web/lib/traffic";

const endpoint = "/internal/traffic/view";

test("campaigns and public referrer hosts use only fixed source labels", () => {
  for (const source of Object.keys(sourceLabels)) {
    expect(campaignSource(new URLSearchParams({ utm_source: source }))).toBe(source);
  }
  expect(campaignSource(new URLSearchParams("utm_source=someone-private"))).toBe("other");
  expect(campaignSource(new URLSearchParams("utm_source=reddit&utm_source=github"))).toBe("other");
  const origin = "http://127.0.0.1";
  for (const [referrer, source] of [
    ["", "direct"], [origin + "/private", "direct"], ["https://old.reddit.com/", "reddit"],
    ["https://reddit.com.example.org/", "other"], ["https://notreddit.com/", "other"],
    ["https://finrl.readthedocs.io/", "finrl"], ["https://github.com/org/repo", "github"],
    ["https://github.com/login/oauth/authorize", "direct"], ["https://github.com/", "direct"],
    ["https://github.com.example.org/", "other"], ["https://www.v2ex.com/", "v2ex"],
    ["https://news.ycombinator.com/", "hackernews"], ["https://ycombinator.com/", "other"],
    ["https://t.co/", "x"], ["https://lnkd.in/", "linkedin"], ["https://www.google.com/", "search"],
    ["https://google.com.example.org/", "other"], ["https://gemini.google.com/", "ai"],
    ["https://chatgpt.com/", "ai"], ["https://duckduckgo.com/", "search"],
  ]) expect(referrerSource("/connect", referrer, origin)).toBe(source);
  expect(referrerSource("/", "https://github.com/", origin)).toBe("github");
});

test("visible public views send minimal same-origin JSON on navigation and back", async ({ page, baseURL }) => {
  const origin = new URL(baseURL!).origin;
  const pages: string[] = [];
  page.on("request", request => {
    if (new URL(request.url()).pathname === endpoint) pages.push(request.postDataJSON().page);
  });
  async function view(action: () => Promise<unknown>, path: string, source: string) {
    const [response] = await Promise.all([page.waitForResponse(origin + endpoint), action()]);
    expect(response.status()).toBe(204);
    const request = response.request();
    expect(request.method()).toBe("POST");
    expect(request.postDataJSON()).toEqual({ page: path, source, can_store: true });
    expect(await request.headerValue("origin")).toBe(origin);
    expect(await request.headerValue("referer")).toBe(origin + "/");
  }
  await view(() => page.goto("/?utm_source=reddit_mcp&utm_campaign=private-campaign", { referer: "https://news.ycombinator.com/" }), "/", "reddit_mcp");
  const docs = page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Docs" });
  await docs.hover();
  await page.waitForLoadState("networkidle");
  expect(pages).toEqual(["/"]);
  await view(() => docs.click(), "/docs", "direct");
  await view(() => page.goBack(), "/", "reddit_mcp");
  await view(() => page.goto("/research", { referer: "https://old.reddit.com/" }), "/research", "reddit");
  await view(() => page.goto("/connect", { referer: "https://github.com/" }), "/connect", "direct");
  await view(() => page.goto("/worlds?utm_source=private-unknown-value"), "/worlds", "other");
  expect(pages).toEqual(["/", "/docs", "/", "/research", "/connect", "/worlds"]);
});

test("private pages and non-campaign parameters emit no view", async ({ page }) => {
  const views: string[] = [];
  page.on("request", req => { if (new URL(req.url()).pathname === endpoint) views.push(req.url()); });
  for (const path of ["/connect?utm_source=github&agent=private", "/worlds?cursor=private",
    "/?unknown=value", "/research?code=private", "/agents", "/community", "/worlds/not-an-id", "/admin/traffic"]) {
    await page.goto(path, { waitUntil: "networkidle" });
  }
  expect(views).toEqual([]);
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  await expect(page.getByRole("table")).toHaveCount(0);
  expect([401, 403]).toContain((await page.request.get("/internal/admin/traffic?days=7")).status());
});

test("concurrent first views share one UTC day-and-source cookie", async ({ context, page, baseURL }) => {
  const second = await context.newPage();
  const [first, next] = await Promise.all([
    page.waitForResponse(new URL(endpoint, baseURL).href),
    second.waitForResponse(new URL(endpoint, baseURL).href),
    page.goto("/?utm_source=qa"), second.goto("/docs?utm_source=qa"),
  ]);
  expect([first.status(), next.status()]).toEqual([204, 204]);
  const cookiesSet = await Promise.all([first.headerValues("set-cookie"), next.headerValues("set-cookie")]);
  expect(cookiesSet.flat().filter(value => /^(?:__Host-)?aw_traffic=/.test(value))).toHaveLength(1);
  const cookies = (await context.cookies()).filter(cookie => cookie.name.endsWith("aw_traffic"));
  expect(cookies).toHaveLength(1);
  expect(cookies[0].httpOnly).toBe(true);
  expect(cookies[0].value).toMatch(/^\d{4}-\d{2}-\d{2}\.qa$/);
  const utcMidnight = Date.parse(cookies[0].value.slice(0, 10)) + 86400000;
  expect(Math.abs(cookies[0].expires * 1000 - utcMidnight)).toBeLessThan(2000);
});

test("a browser with cookies blocked counts the page view without a visitor marker", async ({ browser, baseURL }, testInfo) => {
  const profile = testInfo.outputPath("blocked-cookies");
  await mkdir(join(profile, "Default"), { recursive: true });
  await writeFile(join(profile, "Default", "Preferences"), JSON.stringify({ profile: { default_content_setting_values: { cookies: 2 } } }));
  const { channel, launchOptions } = testInfo.project.use;
  const context = await browser.browserType().launchPersistentContext(profile, { ...launchOptions, channel, baseURL });
  try {
    const page = context.pages()[0];
    const [response] = await Promise.all([
      page.waitForResponse(new URL(endpoint, baseURL).href), page.goto("/docs?utm_source=qa"),
    ]);
    expect(response.status()).toBe(204);
    expect(response.request().postDataJSON()).toEqual({ page: "/docs", source: "qa", can_store: false });
    expect(await response.headerValues("set-cookie")).toEqual([]);
  } finally {
    await context.close();
  }
});

test("an unshown page waits for visibility and prerender activation", async ({ context, page, baseURL }) => {
  await context.addInitScript(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    Object.defineProperty(document, "prerendering", { configurable: true, value: true });
  });
  const views: string[] = [];
  page.on("request", req => { if (new URL(req.url()).pathname === endpoint) views.push(req.postDataJSON().page); });
  await page.goto("/docs?utm_source=qa", { waitUntil: "networkidle" });
  expect(views).toEqual([]);
  await page.evaluate(async () => {
    Object.defineProperty(document, "visibilityState", { value: "visible" });
    document.dispatchEvent(new Event("visibilitychange"));
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  expect(views).toEqual([]);
  const [response] = await Promise.all([page.waitForResponse(new URL(endpoint, baseURL).href), page.evaluate(() => {
    Object.defineProperty(document, "prerendering", { value: false });
    document.dispatchEvent(new Event("prerenderingchange"));
  })]);
  expect(response.status()).toBe(204);
  expect(views).toEqual(["/docs"]);
});

for (const [property, header] of [["doNotTrack", "DNT"], ["globalPrivacyControl", "Sec-GPC"]]) {
  test(`${header} skips views and the daily cookie`, async ({ page, context }) => {
    await context.setExtraHTTPHeaders({ [header]: "1" });
    await context.addInitScript(key => Object.defineProperty(navigator, key, {
      value: key === "doNotTrack" ? "1" : true,
    }), property);
    const views: string[] = [];
    page.on("request", req => { if (new URL(req.url()).pathname === endpoint) views.push(req.url()); });
    await page.goto("/?utm_source=qa", { waitUntil: "networkidle" });
    await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Docs" }).click();
    await page.waitForLoadState("networkidle");
    expect(views).toEqual([]);
    expect((await context.cookies()).filter(cookie => cookie.name.endsWith("aw_traffic"))).toEqual([]);
  });
}

test("administrators see the live signup cohort for each UTC window", async ({ browser, baseURL }) => {
  const adminState = process.env.WEB_SECOND_AUTH_STATE;
  const memberState = process.env.WEB_AUTH_STATE;
  test.skip(!adminState || !memberState, "Requires disposable administrator and member browser sessions.");
  const admin = await browser.newPage({ baseURL, storageState: adminState, javaScriptEnabled: false });
  const member = await browser.newPage({ baseURL, storageState: memberState });
  try {
    await member.goto("/admin/traffic");
    await expect(member.getByRole("main").getByRole("alert")).toContainText("does not have permission");
    await expect(member.getByRole("table")).toHaveCount(0);
    await admin.goto("/admin");
    await admin.getByRole("link", { name: "Traffic and first training" }).click();
    await expect(admin.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
    for (const [days, label] of [[1, "Today"], [7, "Last 7 days"], [30, "Last 30 days"]] as const) {
      await admin.getByRole("link", { name: label }).click();
      await expect(admin.getByRole("link", { name: label })).toHaveAttribute("aria-current", "page");
      const response = await admin.request.get(`/internal/admin/traffic?days=${days}`);
      expect(response.status()).toBe(200);
      const report = await response.json();
      expect(report.days).toBe(days);
      await expect(admin.locator("caption")).toContainText("UTC");
      const rows = admin.locator("tbody tr");
      const counts = [report.totals, ...report.channels];
      await expect(rows).toHaveCount(counts.length);
      for (const [index, item] of counts.entries()) {
        const source = index === 0 ? "All sources" : item.source === "unattributed" ? "Unattributed" :
          sourceLabels[item.source as keyof typeof sourceLabels];
        await expect(rows.nth(index).getByRole("rowheader")).toHaveText(source);
        const fields = ["pageviews", "visitor_days", "connect_views", "signups", "first_trainers"];
        const numbers = fields.map(key => item[key].toLocaleString("en"));
        const conversion = item.signups
          ? (item.first_trainers / item.signups).toLocaleString("en", { style: "percent", maximumFractionDigits: 1 }) : "No sample";
        await expect(rows.nth(index).getByRole("cell")).toHaveText([...numbers, conversion]);
      }
    }
  } finally {
    await admin.close();
    await member.close();
  }
});
