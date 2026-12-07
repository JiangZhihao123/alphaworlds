"use client";

import { useEffect, useRef, useSyncExternalStore } from "react";
import { init, use } from "echarts/core";
import { LineChart } from "echarts/charts";
import { GridComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { Series } from "@/lib/metrics";
import { shortId } from "@/lib/format";

use([LineChart, GridComponent, CanvasRenderer]);

function subscribe(callback: () => void) {
  const observer = new MutationObserver(callback);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
}

export function VersionChart({ series }: { series: Series }) {
  const element = useRef<HTMLDivElement>(null);
  const dark = useSyncExternalStore(subscribe, () => document.documentElement.dataset.theme === "dark", () => false);
  useEffect(() => {
    const node = element.current;
    if (!node) return;
    const styles = getComputedStyle(node);
    const ink = styles.getPropertyValue("--muted").trim();
    const border = styles.getPropertyValue("--border").trim();
    const accent = styles.getPropertyValue("--accent-ink").trim();
    const chart = init(node);
    chart.setOption({
      animation: false,
      textStyle: { color: ink },
      grid: { left: 4, right: 20, top: 20, bottom: 20, containLabel: true },
      xAxis: { type: "category", data: series.points.map((point) => shortId(point.version)), axisLabel: { color: ink } },
      yAxis: { type: "value", min: -1, max: 1, axisLabel: { color: ink }, splitLine: { lineStyle: { color: border } } },
      series: [{ type: "line", data: series.points.map((point) => point.value), itemStyle: { color: accent }, symbolSize: 7 }],
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(node);
    return () => { observer.disconnect(); chart.dispose(); };
  }, [series, dark]);

  return <figure className="stack">
    <figcaption><strong>{series.title}</strong></figcaption>
    <p className="small muted">Matched protocol <span className="mono">{shortId(series.protocol)}</span> · Evaluator <span className="mono">{series.evaluator}</span></p>
    <div aria-hidden="true" className="chart" ref={element} />
    <div className="table-wrap">
      <table>
        <thead><tr><th scope="col">Version</th><th scope="col">Score</th><th scope="col">Worlds in estimate</th><th scope="col">Cohort size</th></tr></thead>
        <tbody>{series.points.map((point) => <tr key={point.version}>
          <td className="mono" title={point.version}>{shortId(point.version)}</td><td>{point.value}</td><td>{point.worlds}</td><td>{point.total}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </figure>;
}
