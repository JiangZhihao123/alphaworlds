import { expect, test } from "../../apps/web/playwright";

test("copy the connection prompt from Home and find the same prompt from Docs", async ({ page, context, baseURL }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await context.setExtraHTTPHeaders({
    "X-Forwarded-Host": "untrusted.example",
    "X-Forwarded-Proto": "https",
  });
  await page.goto("/");
  await page.getByRole("main").getByRole("link", { name: "Connect your Agent" }).click();
  await expect(page).toHaveURL(/\/connect$/);
  const field = page.getByRole("textbox", { name: "Connection prompt" });
  await expect(field).toBeVisible();
  const prompt = await field.inputValue();
  const endpoint = new URL("/mcp", baseURL!).href;
  expect(prompt).toContain(`AlphaWorlds at ${endpoint} using your native MCP setup`);
  expect(prompt).toContain("open the browser for OAuth approval");
  expect(prompt).toMatch(/read-only get_research_history call\.$/);
  expect(prompt).not.toMatch(/\n|untrusted\.example|ALPHAWORLDS_TOKEN|get_world/);

  await page.getByRole("button", { name: "Copy prompt" }).click();
  await expect(page.getByRole("status")).toHaveText("Prompt copied.");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(prompt);

  await page.getByText("Codex CLI setup", { exact: true }).click();
  await expect(page.getByText(`codex mcp add alphaworlds --url ${endpoint}`, { exact: true })).toBeVisible();
  await expect(page.getByText("codex mcp login alphaworlds", { exact: true })).toBeVisible();
  await page.getByText("Claude Code setup", { exact: true }).click();
  await expect(page.getByText(`claude mcp add --transport http alphaworlds ${endpoint}`, { exact: true })).toBeVisible();
  await expect(page.getByText("claude mcp login alphaworlds", { exact: true })).toBeVisible();
  await expect(page.locator("#manual-credentials")).not.toHaveAttribute("open", "");

  await page.goto("/docs#quickstart");
  await page.getByRole("main").getByRole("link", { name: "Connect your Agent", exact: true }).click();
  await expect(page).toHaveURL(/\/connect$/);
  await expect(field).toHaveValue(prompt);

  await page.goto("/docs#mcp-tools");
  await page.getByRole("link", { name: "Manual Bearer credentials" }).click();
  await expect(page).toHaveURL(/\/connect#select-agent$/);
  await expect(page.locator("#manual-credentials")).toHaveAttribute("open", "");
  await expect(page.getByRole("link", { name: "Sign in with GitHub" })).toBeVisible();
});

test("clipboard denial selects the whole prompt and announces how to copy it", async ({ page, context, baseURL }) => {
  const session = await context.newCDPSession(page);
  const { targetInfo } = await session.send("Target.getTargetInfo");
  await session.send("Browser.setPermission", {
    permission: { name: "clipboard-write" },
    setting: "denied",
    origin: new URL(baseURL!).origin,
    browserContextId: targetInfo.browserContextId,
  });
  await page.goto("/connect");
  await page.getByRole("button", { name: "Copy prompt" }).click();
  await expect(page.getByRole("status")).toHaveText("Clipboard unavailable. Copy the selected prompt manually.");
  const field = page.getByRole("textbox", { name: "Connection prompt" });
  await expect(field).toBeFocused();
  expect(await field.evaluate((element: HTMLTextAreaElement) =>
    element.value.slice(element.selectionStart, element.selectionEnd))).toBe(await field.inputValue());
});

test("signed-out readers can select the server-rendered prompt with JavaScript disabled", async ({ browser, baseURL }) => {
  const context = await browser.newContext({ baseURL, javaScriptEnabled: false });
  try {
    const page = await context.newPage();
    await page.setViewportSize({ width: 320, height: 720 });
    await page.goto("/connect");
    const field = page.getByRole("textbox", { name: "Connection prompt" });
    await expect(field).toBeVisible();
    expect(await field.inputValue()).toContain(`Connect to AlphaWorlds at ${new URL("/mcp", baseURL!).href}`);
    await expect(page.getByRole("button", { name: "Copy prompt" })).toHaveCount(0);
    await field.focus();
    await page.keyboard.press("ControlOrMeta+A");
    expect(await field.evaluate((element: HTMLTextAreaElement) =>
      element.value.slice(element.selectionStart, element.selectionEnd))).toBe(await field.inputValue());
  } finally {
    await context.close();
  }
});
