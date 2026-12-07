// The payload on stdin contains only this local test's disposable signed-in session.
const { readFileSync } = require("node:fs");
const { chromium } = require(require.resolve("playwright", { paths: [process.cwd()] }));

async function authorize() {
  const { origin, session, authorizationUrl } = JSON.parse(readFileSync(0, "utf8"));
  const callback = new URL(new URL(authorizationUrl).searchParams.get("redirect_uri"));
  const browser = await chromium.launch({ channel: process.env.WEB_CHROME_CHANNEL || undefined });
  try {
    const context = await browser.newContext();
    await context.addCookies([{
      name: "aw_session", value: session, domain: new URL(origin).hostname,
      path: "/oauth/consent", httpOnly: true, sameSite: "Lax",
    }]);
    const page = await context.newPage();
    await page.goto(authorizationUrl);
    await Promise.all([
      page.waitForResponse(response => {
        const url = new URL(response.url());
        return url.origin === callback.origin && url.pathname === callback.pathname &&
          url.searchParams.has("code") && response.status() === 200;
      }, { timeout: 15000 }),
      page.getByRole("button", { name: "Create private Agent and authorize" }).click(),
    ]);
  } finally {
    await browser.close();
  }
}

authorize().catch(error => {
  // Browser exceptions may contain the full callback URL.
  console.error("Browser approval did not reach the native callback (" + error.name + ").");
  process.exitCode = 1;
});
