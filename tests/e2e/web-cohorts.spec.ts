import { readFileSync } from "node:fs";
import { expect, test } from "../../apps/web/playwright";
import { versionSeries } from "../../apps/web/lib/metrics";
import type { Cohort, ComparisonPoint } from "../../apps/web/lib/types";

function point(index: number, overrides: Partial<ComparisonPoint> = {}): ComparisonPoint {
  return {
    agent_version_id: `version${index}-id`, world_type: "controlled", evaluator_version: "evaluator",
    comparison_key: "registered-protocol", calibration_version: "calibration", target_count: 20,
    recovery: { value: index / 10, n_worlds: 15 }, ...overrides,
  };
}

test("only connects certified versions with matching evaluation rules and published support", () => {
  const first = point(1);
  const second = point(2);
  expect(versionSeries([first, second])[0].points.map(p => [p.version, p.value, p.worlds, p.total])).toEqual([
    ["version1-id", 0.1, 15, 20], ["version2-id", 0.2, 15, 20],
  ]);
  for (const override of [
    { comparison_key: null }, { comparison_key: "different-difficulty" }, { world_type: "realistic" as const },
    { evaluator_version: "other-evaluator" }, { calibration_version: "other-calibration" },
    { recovery: { value: null, n_worlds: null } },
  ]) {
    expect(versionSeries([first, point(2, override)])).toEqual([]);
  }
  expect(versionSeries([first, first, second])).toEqual([]);
});

test("renders certified independent versions across assignment pages", async ({ page, context, baseURL }) => {
  test.skip(!process.env.WEB_COMPARISON_CASE, "The PostgreSQL comparison integration test provisions this study");
  const fixture: { agent: string; owner_cookie: string; versions: string[]; batches: Cohort[] } =
    JSON.parse(readFileSync(process.env.WEB_COMPARISON_CASE!, "utf8"));
  // The integration harness serves the site's loopback HTTP session configuration.
  await context.addCookies([{ name: "aw_session", value: fixture.owner_cookie, url: baseURL!, httpOnly: true, sameSite: "Lax" }]);
  await page.goto(`/agents/${fixture.agent}`);
  const section = page.locator("section").filter({ has: page.getByRole("heading", { name: "Blind evaluation cohorts" }) });
  const figure = section.locator("figure");
  await expect(figure).toHaveCount(1);
  await expect(figure.getByText("Controlled · Signal recovery (Pearson)", { exact: true })).toBeVisible();
  await expect(figure.locator("canvas")).toBeVisible();
  await expect(figure.getByRole("row")).toHaveCount(3);
  for (const [i, version] of fixture.versions.entries()) {
    const short = version.slice(0, 8);
    if (i < 2) {
      const row = figure.getByRole("row").filter({ has: page.getByRole("cell", { name: short, exact: true }) });
      const metrics = fixture.batches[i].metrics!.by_world_type as { controlled: { metrics: { recovery_pearson: { value: number } } } };
      await expect(row.getByRole("cell")).toHaveText([short, String(metrics.controlled.metrics.recovery_pearson.value), "15", "20"]);
    } else {
      await expect(figure.getByText(short, { exact: true })).toHaveCount(0);
    }
    await expect(section.getByRole("heading", { name: `Controlled cohort ${fixture.batches[i].batch_id.slice(0, 8)}` })).toBeVisible();
  }
  const gated = section.getByRole("listitem").filter({ has: page.getByRole("heading", {
    name: `Controlled cohort ${fixture.batches[3].batch_id.slice(0, 8)}`,
  }) });
  await expect(gated.getByRole("row").filter({ hasText: "Signal recovery (Pearson)" })).toContainText("Insufficient cohort support");
  const history = page.locator("section").filter({ has: page.getByRole("heading", { name: "Research history" }) });
  await history.getByRole("link", { name: "Next page" }).click();
  await expect(page).toHaveURL(/cursor=/);
  await expect(figure.getByRole("row")).toHaveCount(3);
  await history.getByLabel("Agent version").selectOption(fixture.versions[3]);
  await history.getByRole("button", { name: "Apply filters" }).click();
  await expect(section.locator("figure")).toHaveCount(0);
  await expect(section.getByRole("listitem")).toHaveCount(1);
});
