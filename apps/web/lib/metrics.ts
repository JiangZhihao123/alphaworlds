import type { Cohort, ComparisonPoint, EvaluationMetrics } from "./types";
import { worldTitle } from "./format";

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
  protocol: string;
  evaluator: string;
  points: { version: string; value: number; worlds: number; total: number }[];
};

export function versionSeries(points: ComparisonPoint[]): Series[] {
  const groups = new Map<string, Series>();
  for (const point of points) {
    const { value, n_worlds } = point.recovery;
    if (!point.comparison_key || !point.calibration_version || value === null || n_worlds === null || n_worlds <= 0) continue;
    const group = JSON.stringify([point.world_type, point.evaluator_version, point.calibration_version, point.comparison_key]);
    const key = point.world_type === "controlled" ? "recovery_pearson" : "injected_recovery_pearson";
    const series = groups.get(group) ?? {
      title: `${worldTitle[point.world_type]} · ${metricNames[key]}`, protocol: point.comparison_key,
      evaluator: point.evaluator_version, points: [],
    };
    series.points.push({ version: point.agent_version_id, value, worlds: n_worlds, total: point.target_count });
    groups.set(group, series);
  }
  return [...groups.values()].filter(({ points }) =>
    points.length >= 2 && new Set(points.map((point) => point.version)).size === points.length);
}
