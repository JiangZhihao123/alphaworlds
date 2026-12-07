import type { Cohort, EvaluationMetrics, Version } from "./types";
import { shortId, worldTitle } from "./format";

const metricNames = {
  tpr: "Discovery rate",
  fpr: "False-positive rate",
  miss_rate: "Miss rate",
  precision: "Precision",
  recovery_pearson: "Signal recovery (Pearson)",
  recovery_spearman: "Signal recovery (Spearman)",
  injected_recovery_pearson: "Injected signal recovery (Pearson)",
  injected_recovery_spearman: "Injected signal recovery (Spearman)",
  return_ic: "Independent-path return IC",
  paired_background_ic: "Paired background IC",
  injected_claim_rate: "Claim rate on injected backgrounds",
  uninjected_claim_rate: "Claim rate on uninjected backgrounds",
  brier_score: "Confidence Brier score",
  net_log_return: "Simulated net log return",
  turnover: "Simulated turnover",
  annualized_volatility: "Simulated annualized volatility",
  max_drawdown: "Simulated max drawdown",
} as const;
type Key = keyof typeof metricNames;

export function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown> : null;
}

function number(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function metrics(raw: EvaluationMetrics | null) {
  const data = record(raw?.metrics) ?? raw;
  if (!data) return [];
  return (Object.keys(metricNames) as Key[]).flatMap((key) => {
    if (!(key in data)) return [];
    const metric = record(data[key]);
    const ci = metric?.ci95;
    const bounds = Array.isArray(ci) && ci.length === 2 ? ci.map(number) : [];
    return [{
      key,
      name: metricNames[key],
      value: number(metric ? metric.value : data[key]),
      worlds: number(metric?.n_worlds),
      paths: number(metric?.n_paths),
      ci: bounds.length === 2 && bounds[0] !== null && bounds[1] !== null
        ? [bounds[0], bounds[1]] as const : null,
      reason: typeof metric?.reason === "string" ? metric.reason : null,
    }];
  });
}

export function cohortMetrics(cohort: Cohort) {
  return metrics(record(record(record(cohort.metrics?.by_world_type)?.[cohort.world_type])?.metrics));
}

export type Series = {
  title: string;
  points: { version: string; value: number; worlds: number }[];
};

export function versionSeries(cohorts: Cohort[], versions: Version[]): Series[] {
  const versionDates = new Map(versions.map((version) => [version.id, version.created_at]));
  const groups = new Map<string, (Series["points"][number] & { id: string; date: string; name: string })[]>();
  for (const cohort of cohorts) {
    const version = versionDates.get(cohort.agent_version_id);
    if (!cohort.comparison_key || !version || cohort.status !== "completed") continue;
    const key = cohort.world_type === "controlled" ? "recovery_pearson" : "injected_recovery_pearson";
    const metric = cohortMetrics(cohort).find((entry) => entry.key === key);
    if (!metric || metric.value === null || metric.worlds === null || metric.worlds <= 0) continue;
    const group = JSON.stringify([cohort.world_type, cohort.evaluator_version, cohort.metrics?.calibration_version, cohort.comparison_key]);
    const points = groups.get(group) ?? [];
    points.push({
      id: cohort.agent_version_id, date: version, version: shortId(cohort.agent_version_id),
      value: metric.value, worlds: metric.worlds, name: `${worldTitle[cohort.world_type]} · ${metric.name}`,
    });
    groups.set(group, points);
  }
  return [...groups.values()].flatMap((points) => {
    if (points.length < 2 || new Set(points.map((point) => point.id)).size !== points.length) return [];
    const ordered = points.sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
    return [{ title: ordered[0].name, points: ordered.map(({ version, value, worlds }) => ({ version, value, worlds })) }];
  });
}
