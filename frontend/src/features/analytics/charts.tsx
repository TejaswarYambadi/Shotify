// Charts (dataviz skill): one validated hue (light #2563C9 / dark #5B8FE6), 2px line,
// recessive grid, crosshair tooltip, no dual axes, and a table view for every chart.
import { useEffect, useId, useState } from "react";
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { breakdownLabel, formatCompact, formatDay, formatInt } from "../../shared/format";
import type { BreakdownItem, DailyPoint } from "./api";
import s from "./analytics.module.css";

/** Resolve design tokens for SVG attributes (var() isn't reliable there); follows dark mode. */
export function useTokens() {
  const read = () => {
    const cs = getComputedStyle(document.documentElement);
    const v = (n: string) => cs.getPropertyValue(n).trim();
    return { chart: v("--chart"), grid: v("--chart-grid"), slate: v("--slate"), surface: v("--surface"), caution: v("--caution") };
  };
  const [tokens, setTokens] = useState(read);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setTokens(read());
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);
  return tokens;
}

export interface VersionMarker {
  day: string; // UTC day the destination changed
  version: number;
}

export function DailyChart({
  data,
  height = 240,
  markers = [],
  label,
}: {
  data: DailyPoint[];
  height?: number;
  markers?: VersionMarker[];
  label: string;
}) {
  const t = useTokens();
  const gradId = useId().replace(/:/g, "");
  const [asTable, setAsTable] = useState(false);
  const long = data.length > 60;
  const max = Math.max(0, ...data.map((d) => d.clicks));
  const visibleMarkers = markers.filter((m) => data.some((d) => d.day === m.day));

  return (
    <figure className={s.chartFigure}>
      <figcaption className="visually-hidden">{label}</figcaption>
      {asTable ? (
        <div className={s.chartTable}>
          <table>
            <thead>
              <tr>
                <th scope="col">Day (UTC)</th>
                <th scope="col" className={s.num}>
                  Clicks
                </th>
              </tr>
            </thead>
            <tbody>
              {data
                .filter((d) => d.clicks > 0)
                .map((d) => (
                  <tr key={d.day}>
                    <td>{formatDay(d.day, true)}</td>
                    <td className={s.num}>{formatInt(d.clicks)}</td>
                  </tr>
                ))}
              {data.every((d) => d.clicks === 0) && (
                <tr>
                  <td colSpan={2}>No clicks in this period.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <div style={{ height }} role="img" aria-label={`${label}. Use "Show as table" for the values.`}>
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <defs>
                <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={t.chart} stopOpacity={0.22} />
                  <stop offset="100%" stopColor={t.chart} stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid vertical={false} stroke={t.grid} />
              <XAxis
                dataKey="day"
                tickFormatter={(d: string) => formatDay(d, long && d.endsWith("-01") && d.slice(5, 7) === "01")}
                tick={{ fill: t.slate, fontSize: 12 }}
                tickLine={false}
                axisLine={{ stroke: t.grid }}
                minTickGap={28}
              />
              <YAxis
                allowDecimals={false}
                domain={[0, max === 0 ? 4 : "auto"]}
                tickFormatter={(n: number) => formatCompact(n)}
                tick={{ fill: t.slate, fontSize: 12 }}
                tickLine={false}
                axisLine={false}
                width={40}
              />
              {visibleMarkers.map((m) => (
                <ReferenceLine
                  key={m.version}
                  x={m.day}
                  stroke={t.caution}
                  strokeDasharray="3 3"
                  label={{ value: `v${m.version}`, position: "insideTopRight", fill: t.slate, fontSize: 11 }}
                />
              ))}
              <Tooltip
                cursor={{ stroke: t.slate, strokeWidth: 1 }}
                content={({ active, payload }) => {
                  if (!active || !payload?.length) return null;
                  const p = payload[0].payload as DailyPoint;
                  return (
                    <div className={s.tooltip}>
                      <span className={s.tooltipDay}>{formatDay(p.day, true)}</span>
                      <strong>
                        {formatInt(p.clicks)} {p.clicks === 1 ? "click" : "clicks"}
                      </strong>
                    </div>
                  );
                }}
              />
              <Area
                type="monotone"
                dataKey="clicks"
                stroke={t.chart}
                strokeWidth={2}
                fill={`url(#${gradId})`}
                activeDot={{ r: 4, stroke: t.surface, strokeWidth: 2, fill: t.chart }}
                isAnimationActive={false}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
      <button type="button" className={s.tableToggle} onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
        {asTable ? "Show as chart" : "Show as table"}
      </button>
    </figure>
  );
}

/** Ranked horizontal bars in plain HTML: every value is direct-labelled, so no tooltip
 *  is needed and screen readers get a real list. */
export function BreakdownBars({ dimension, items, total }: { dimension: string; items: BreakdownItem[]; total: number }) {
  if (items.length === 0) return <p className={s.noData}>No clicks in this period.</p>;
  const max = Math.max(...items.map((i) => i.clicks));
  return (
    <ol className={s.bars}>
      {items.map((item, i) => {
        const pct = total > 0 ? Math.round((item.clicks / total) * 100) : 0;
        return (
          <li key={`${item.value ?? "null"}-${i}`} className={s.bar}>
            <div className={s.barLabelRow}>
              <span className={s.barLabel}>{breakdownLabel(dimension, item.value)}</span>
              <span className={s.barValue}>
                {formatInt(item.clicks)} <span className={s.barPct}>{pct}%</span>
              </span>
            </div>
            <span className={s.barTrack} aria-hidden="true">
              <span className={s.barFill} style={{ width: `${Math.max(2, (item.clicks / max) * 100)}%` }} />
            </span>
          </li>
        );
      })}
    </ol>
  );
}
