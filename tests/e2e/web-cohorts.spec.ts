import { expect, test } from "../../apps/web/playwright";
import { versionSeries } from "../../apps/web/lib/metrics";
import type { Cohort, Version } from "../../apps/web/lib/types";

const versions: Version[] = [1, 2].map((index) => ({
  id: `version${index}-id`, parent_id: null, created_at: `2026-01-0${index}T00:00:00Z`,
  base_model: null, runtime: null, config_hash: null, change_summary: null,
}));

function cohort(index: number, overrides: Partial<Cohort> = {}): Cohort {
  return {
    batch_id: `batch-${index}`,
    agent_version_id: versions[index - 1].id,
    world_type: "controlled",
    evaluator_version: "evaluator",
    comparison_key: "matched-distribution",
    completed_count: 20,
    target_count: 20,
    status: "completed",
    metrics: {
      calibration_version: "calibration",
      by_world_type: {
        controlled: { metrics: { recovery_pearson: { value: index / 10, n_worlds: 10 } } },
        realistic: { metrics: { injected_recovery_pearson: { value: index / 10, n_worlds: 10 } } },
      },
    },
    ...overrides,
  };
}

test("only connects verified comparable versions and retains per-metric sample sizes", () => {
  const first = cohort(1);
  const second = cohort(2);
  expect(versionSeries([second, first], versions)[0].points).toEqual([
    { version: "version1", value: 0.1, worlds: 10 },
    { version: "version2", value: 0.2, worlds: 10 },
  ]);
  for (const override of [
    { comparison_key: null },
    { comparison_key: "different-distribution" },
    { world_type: "realistic" as const },
    { evaluator_version: "other-evaluator" },
    { status: "open" },
    { metrics: { ...second.metrics, calibration_version: "other-calibration" } },
    { metrics: { by_world_type: { controlled: { metrics: { recovery_pearson: { value: null, n_worlds: null } } } } } },
  ]) {
    expect(versionSeries([first, cohort(2, override)], versions)).toEqual([]);
  }
  expect(versionSeries([first, { ...first, batch_id: "another" }, second], versions)).toEqual([]);
});
