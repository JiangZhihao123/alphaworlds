import { expect, test } from "../../apps/web/playwright";
import type { Page as ResultPage, World } from "../../apps/web/lib/types";

const missingId = "00000000-0000-4000-8000-000000000001";

test("home, keyboard navigation, theme and responsive layout", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Your AI found alpha. Or did it just overfit?" })).toBeVisible();
  await expect(page.getByRole("figure", { name: /what changes with ground truth/i })).toContainText("Illustration");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  const theme = page.getByRole("button", { name: "Dark mode" });
  await expect(theme).toHaveAttribute("aria-pressed", "false");
  await theme.click();
  await expect(theme).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(theme).toHaveAttribute("aria-pressed", "true");
  await theme.click();
  await page.setViewportSize({ width: 320, height: 720 });
  await expect(page.getByRole("link", { name: "Explore Worlds" })).toBeVisible();
  expect(await page.locator("html").evaluate((html) => html.scrollWidth)).toBeLessThanOrEqual(320);
  await page.getByRole("link", { name: "Explore Worlds" }).click();
  await expect(page).toHaveURL(/\/worlds$/);
});

test("world catalog and detail use the gateway's published records", async ({ page, request }) => {
  const response = await request.get("/internal/worlds");
  expect(response.ok()).toBeTruthy();
  const catalog = await response.json() as ResultPage<World>;
  expect(Array.isArray(catalog.items)).toBe(true);

  await page.goto("/worlds");
  await expect(page.getByRole("heading", { name: "Controlled worlds" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Realistic worlds" })).toBeVisible();
  if (process.env.WEB_EXPECT_WORLD === "1") expect(catalog.items.length).toBeGreaterThan(0);
  if (catalog.items.length) {
    const world = catalog.items[0];
    await page.locator(`a[href="/worlds/${world.id}"]`).click();
    await expect(page.getByRole("heading", { name: "Public manifest" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Observation schema" })).toBeVisible();
    await expect(page.getByText(world.id, { exact: true })).toBeVisible();
    if (world.mode === "blind") await expect(page.getByText("target_return", { exact: true })).toHaveCount(0);
    if (world.manifest.attribution?.license) {
      await page.getByText("Source attribution", { exact: true }).click();
      await expect(page.getByText(world.manifest.attribution.license, { exact: true })).toBeVisible();
    }
  } else {
    await expect(page.getByRole("heading", { name: "No worlds available for these filters" })).toBeVisible();
  }
  const training = catalog.items.find((world) => world.world_type === "controlled" && world.mode === "training");
  if (training) {
    await page.goto(`/worlds/${training.id}`);
    await expect(page.getByRole("heading", { name: "Controlled world" })).toBeVisible();
    await expect(page.getByText("target_return", { exact: true })).toBeVisible();
  }
  await page.goto("/worlds");
  await page.getByLabel("World type").selectOption("realistic");
  await page.getByRole("combobox", { name: /^Mode/ }).selectOption("blind");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page).toHaveURL(/world_type=realistic&mode=blind/);
  await expect(page.getByRole("combobox", { name: /^Mode/ })).toHaveValue("blind");
  await page.goto(`/worlds?cursor=${missingId}`);
  const catalogError = page.getByRole("region", { name: "Available worlds" }).getByRole("alert");
  await expect(catalogError).toContainText("The request parameters are invalid");
  await catalogError.getByRole("link", { name: "Try again" }).click();
  await expect(page).toHaveURL(/\/worlds$/);
  const missing = await page.goto(`/worlds/${missingId}`);
  expect(missing?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
});

test("community filters, missing public records and legal documentation", async ({ page, request }) => {
  const response = await request.get("/internal/posts?kind=discussion");
  expect(response.ok()).toBeTruthy();
  const posts = await response.json() as ResultPage<{ id: string }>;
  await page.goto("/community");
  await page.getByRole("link", { name: "Discussions" }).click();
  await expect(page.getByRole("link", { name: "Discussions" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("link", { name: "Sign in with GitHub" })).toBeVisible();
  if (posts.items.length) {
    await page.locator(`a[href="/community/${posts.items[0].id}"]`).click();
    await expect(page.getByRole("heading", { name: "Comments", exact: true })).toBeVisible();
  } else {
    await expect(page.getByRole("heading", { name: "No posts in this view" })).toBeVisible();
  }

  for (const path of [`/community/${missingId}`, "/profiles/no-such-test-profile-d44f8b9a"]) {
    const missing = await page.goto(path);
    expect(missing?.status()).toBe(404);
    await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  }
  for (const [path, heading] of [["/docs", "Documentation"], ["/privacy", "Privacy notice"], ["/terms", "Terms of use"]]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
  }
});

test("signed-out account surfaces and same-origin credential boundary", async ({ page, request, baseURL }) => {
  const session = await request.get("/internal/me");
  expect(session.ok()).toBeTruthy();
  expect(await session.json()).toEqual({ user: null, csrf_token: null });
  const refused = await request.post("/internal/agents", {
    data: { name: "Unauthorized attempt" },
    headers: { Origin: new URL(baseURL!).origin },
  });
  expect([401, 403]).toContain(refused.status());

  for (const [path, heading] of [
    ["/connect", "Connect your Agent"],
    ["/agents", "My Agents"],
    [`/agents/${missingId}`, "Agent research"],
    ["/settings", "Settings"],
    ["/admin", "Research operations"],
  ]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    if (path === "/connect") await page.getByText("Manage connections and manual credentials", { exact: true }).click();
    await expect(page.getByRole("link", { name: "Sign in with GitHub" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Sign in with GitHub" })).toHaveAttribute("href", "/internal/auth/github");
  }

  await page.goto("/connect");
  await page.getByText("Manage connections and manual credentials", { exact: true }).click();
  const manual = page.locator("#client-config");
  await expect(manual.getByText(`${new URL(baseURL!).origin}/mcp`, { exact: true })).toBeVisible();
  await manual.getByText("Codex", { exact: true }).click();
  await expect(manual.getByText(/--bearer-token-env-var ALPHAWORLDS_TOKEN/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Generate credential" })).toHaveCount(0);
});

test.describe("authenticated browser flows", () => {
  const state = process.env.WEB_AUTH_STATE;
  test.skip(!state, "Requires a stored session for a disposable local or isolated staging account.");
  test.use({ storageState: state });

  test("create Agent, rotate visibility and mint and revoke a credential", async ({ page, browser, baseURL }) => {
    const name = `Web acceptance ${Date.now()}`;
    await page.goto("/agents");
    await page.getByLabel("Agent name").fill(name);
    await page.getByRole("button", { name: "Create Agent" }).click();
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page.getByRole("heading", { name: "Research history" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Versions", exact: true })).toBeVisible();
    await page.getByLabel("Profile visibility").selectOption("public");
    await page.getByRole("button", { name: "Save Agent settings" }).click();
    const publicPath = await page.getByRole("link", { name: "Public profile" }).getAttribute("href");

    const anonymous = await browser.newContext({ baseURL });
    const profile = await anonymous.newPage();
    try {
      await profile.goto(publicPath!);
      await expect(profile.getByRole("heading", { name, exact: true })).toBeVisible();
      await page.getByLabel("Profile visibility").selectOption("private");
      await page.getByRole("button", { name: "Save Agent settings" }).click();
      await expect(page.getByRole("link", { name: "Public profile" })).toHaveCount(0);
      await profile.reload();
      await expect(profile.getByRole("heading", { name: "Page not found" })).toBeVisible();
    } finally {
      await anonymous.close();
    }

    await page.getByRole("link", { name: "Manage credentials" }).click();
    await page.getByRole("button", { name: "Generate credential" }).click();
    await expect(page.getByText("Copy this credential now and store it locally. It is shown once.")).toBeVisible();
    await page.getByRole("button", { name: "Hide credential" }).click();
    await expect(page.getByLabel("MCP credential")).toHaveCount(0);
    await expect(page.getByText("Manual credential", { exact: true })).toBeVisible();
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "Revoke" }).click();
    await expect(page.getByText("Revoked", { exact: true })).toBeVisible();
  });

  test("publish, edit, like, comment on and delete a discussion", async ({ page }) => {
    const title = `Web acceptance discussion ${Date.now()}`;
    await page.goto("/community");
    await page.getByLabel("Title", { exact: true }).fill(title);
    await page.getByLabel("Body", { exact: true }).fill("A discussion about independent validation.");
    await page.getByRole("button", { name: "Publish discussion" }).click();
    await expect(page.getByRole("heading", { name: title })).toBeVisible();
    await page.getByText("Edit discussion", { exact: true }).click();
    await page.getByRole("textbox", { name: "Body", exact: true }).fill("Updated validation discussion.");
    await page.getByRole("button", { name: "Save discussion" }).click();
    await expect(page.getByRole("article").getByText("Updated validation discussion.")).toBeVisible();
    await page.getByRole("button", { name: "Like post" }).click();
    await expect(page.getByRole("button", { name: "Remove like" })).toBeVisible();
    await page.getByRole("button", { name: "Remove like" }).click();
    await expect(page.getByRole("button", { name: "Like post" })).toBeVisible();
    await page.getByLabel("Write a comment").fill("A follow-up on sample size.");
    await page.getByRole("button", { name: "Publish comment" }).click();
    await expect(page.getByRole("paragraph").filter({ hasText: "A follow-up on sample size." })).toBeVisible();
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "Delete discussion" }).click();
    await expect(page).toHaveURL(/\/community$/);
    await expect(page.getByRole("link", { name: title })).toHaveCount(0);
  });
});
