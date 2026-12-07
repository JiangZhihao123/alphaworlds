import { expect, test } from "../../apps/web/playwright";

test("two accounts participate, report a comment, and see the moderation result", async ({ browser, page: guest, baseURL }) => {
  const memberState = process.env.WEB_AUTH_STATE;
  const moderatorState = process.env.WEB_SECOND_AUTH_STATE;
  test.skip(!memberState || !moderatorState, "Requires separate disposable member and admin browser states.");
  test.slow();

  const member = await browser.newPage({ baseURL, storageState: memberState });
  const moderator = await browser.newPage({ baseURL, storageState: moderatorState });
  try {
    const accounts = [];
    for (const viewer of [member, moderator]) {
      const me = await viewer.request.get("/internal/me");
      expect(me.status()).toBe(200);
      accounts.push((await me.json()).user);
    }
    expect(accounts.map((account) => account?.role)).toEqual(["user", "admin"]);
    expect(accounts[0].id).not.toBe(accounts[1].id);
    expect((await (await guest.request.get("/internal/me")).json()).user).toBeNull();
    expect((await member.request.get("/internal/admin/reports")).status()).toBe(403);

    const run = Date.now();
    const threads: string[] = [];
    for (const [author, reader] of [[member, moderator], [moderator, member]]) {
      const title = `AC-09 discussion ${run}-${threads.length}`;
      await author.goto("/community");
      await author.getByLabel("Title", { exact: true }).fill(title);
      await author.getByLabel("Body", { exact: true }).fill("Replication notes.");
      await author.getByRole("button", { name: "Publish discussion" }).click();
      await expect(author.getByRole("heading", { name: title })).toBeVisible();
      const path = new URL(author.url()).pathname;
      threads.push(path);
      await author.getByText("Edit discussion", { exact: true }).click();
      await author.getByRole("textbox", { name: "Body", exact: true }).fill("Updated replication notes.");
      await author.getByRole("button", { name: "Save discussion" }).click();
      await expect(author.getByRole("article").getByText("Updated replication notes.")).toBeVisible();

      await reader.goto(path);
      await expect(reader.getByText("Updated replication notes.")).toBeVisible();
      await expect(reader.getByText("Edit discussion", { exact: true })).toHaveCount(0);
      await expect(reader.getByRole("button", { name: "Delete discussion" })).toHaveCount(0);
      await reader.getByRole("button", { name: "Like post" }).click();
      await expect(reader.getByRole("button", { name: "Remove like" })).toBeVisible();
      await reader.getByLabel("Write a comment").fill("Replicated independently.");
      await reader.getByRole("button", { name: "Publish comment" }).click();
      await expect(reader.getByText("Edit comment", { exact: true })).toBeVisible();
      await guest.goto(path);
      await expect(guest.getByText("1 like · 1 comment")).toBeVisible();
      await expect(guest.getByText("Replicated independently.")).toBeVisible();
    }

    await member.goto(threads[0]);
    await expect(member.getByText("Edit comment", { exact: true })).toHaveCount(0);
    const reason = `Review off-topic comment ${run}`;
    await member.getByText("Report comment", { exact: true }).click();
    await member.getByLabel("Reason").fill(reason);
    await member.getByRole("button", { name: "Send report" }).click();
    await expect(member.getByText("Report sent.")).toBeVisible();

    await moderator.goto("/admin");
    const reports = moderator.getByRole("listitem").filter({ hasText: reason });
    await expect(reports.getByText("Open", { exact: true })).toBeVisible();
    await reports.getByLabel("Moderation action").selectOption("hide");
    moderator.once("dialog", (dialog) => dialog.accept());
    await reports.getByRole("button", { name: "Resolve report" }).click();
    await expect(reports).toHaveCount(0);
    await moderator.getByRole("link", { name: "Resolved", exact: true }).click();
    await expect(reports.getByText("Resolved", { exact: true })).toBeVisible();
    await guest.goto(threads[0]);
    await expect(guest.getByText("1 like · 0 comments")).toBeVisible();
    await expect(guest.getByText("Replicated independently.")).toHaveCount(0);

    for (const [index, author] of [member, moderator].entries()) {
      await author.goto(threads[index]);
      author.once("dialog", (dialog) => dialog.accept());
      await author.getByRole("button", { name: "Delete discussion" }).click();
      await expect(author).toHaveURL(/\/community$/);
      expect((await guest.goto(threads[index]))?.status()).toBe(404);
    }
  } finally {
    await moderator.close();
    await member.close();
  }
});
