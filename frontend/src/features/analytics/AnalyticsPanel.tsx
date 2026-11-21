import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { errorMessage, isAbort } from "../../shared/api/client";
import { breakdownLabel, formatInt } from "../../shared/format";
import { ErrorState, Panel, Segmented, Skeleton } from "../../shared/ui/Feedback";
import type { DestinationVersion } from "../links/api";
import { analyticsApi, RANGES, type Analytics, type Range } from "./api";
import { BreakdownBars, DailyChart, type VersionMarker } from "./charts";
import s from "./analytics.module.css";

const DIMENSIONS: { key: "countries" | "referrers" | "devices" | "browsers" | "os"; title: string }[] = [
  { key: "countries", title: "Countries" },
  { key: "referrers", title: "Referrers" },
  { key: "devices", title: "Devices" },
  { key: "browsers", title: "Browsers" },
  { key: "os", title: "Operating systems" },
];

export function AnalyticsPanel({ linkId, history }: { linkId: string; history: DestinationVersion[] }) {
  // Range and bot toggle live in the URL (?range=90d&bots=1): shareable and survive reload.
  const [params, setParams] = useSearchParams();
  const rawRange = params.get("range");
  const range: Range = RANGES.some((r) => r.value === rawRange) ? (rawRange as Range) : "30d";
  const includeBots = params.get("bots") === "1";
  const update = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };
  const setRange = (r: Range) => update("range", r === "30d" ? null : r);
  const setIncludeBots = (b: boolean) => update("bots", b ? "1" : null);
  const [data, setData] = useState<Analytics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    analyticsApi
      .forLink(linkId, range, includeBots, ctrl.signal)
      .then(setData)
      .catch((e) => {
        if (!isAbort(e)) setError(errorMessage(e));
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [linkId, range, includeBots, attempt]);

  // Version markers: the UTC day each destination change (v2+) took effect.
  const markers: VersionMarker[] = history
    .filter((v) => v.version > 1)
    .map((v) => ({ version: v.version, day: v.created_at.slice(0, 10) }));

  const rangeLabel = RANGES.find((r) => r.value === range)?.label ?? range;
  const top = (k: (typeof DIMENSIONS)[number]["key"]) => {
    const first = data?.[k][0];
    return first ? breakdownLabel(k, first.value) : "—";
  };

  return (
    <section className={s.analytics} aria-labelledby="analytics-heading">
      <div className={s.controls}>
        <h2 id="analytics-heading">Analytics</h2>
        <div className={s.controlGroup}>
          <Segmented<Range> label="Time range" value={range} options={RANGES} onChange={setRange} />
          <label className={s.botToggle}>
            <input type="checkbox" checked={includeBots} onChange={(e) => setIncludeBots(e.target.checked)} />
            Include bots
          </label>
        </div>
      </div>

      {error ? (
        <ErrorState message={error} onRetry={() => setAttempt((n) => n + 1)} />
      ) : (
        <>
          <dl className={s.strip} aria-busy={loading}>
            <div>
              <dt>Clicks, last {rangeLabel}</dt>
              <dd className={s.stripBig}>{loading || !data ? <Skeleton width={72} height={28} /> : formatInt(data.total)}</dd>
            </div>
            <div>
              <dt>Top country</dt>
              <dd>{loading || !data ? <Skeleton width={96} height={18} /> : top("countries")}</dd>
            </div>
            <div>
              <dt>Top referrer</dt>
              <dd>{loading || !data ? <Skeleton width={96} height={18} /> : top("referrers")}</dd>
            </div>
            <div>
              <dt>Top device</dt>
              <dd>{loading || !data ? <Skeleton width={96} height={18} /> : top("devices")}</dd>
            </div>
          </dl>

          <Panel
            title="Clicks over time"
            sub={`Daily, UTC${includeBots ? ", bots included" : ", bots excluded"}${markers.length ? ". Dashed lines mark destination changes." : ""}`}
          >
            {loading || !data ? (
              <Skeleton height={240} />
            ) : (
              <DailyChart data={data.daily} markers={markers} label={`Daily clicks, last ${rangeLabel}`} />
            )}
          </Panel>

          <div className={s.breakdownGrid}>
            {DIMENSIONS.map((d) => (
              <Panel key={d.key} title={d.title} sub="Top 10" headingLevel={3}>
                {loading || !data ? (
                  <div className={s.barsSkeleton}>
                    <Skeleton height={12} width="80%" />
                    <Skeleton height={12} width="55%" />
                    <Skeleton height={12} width="35%" />
                  </div>
                ) : (
                  <BreakdownBars dimension={d.key} items={data[d.key]} total={data.total} />
                )}
              </Panel>
            ))}
            {data && data.versions.length > 0 && !loading && (
              <Panel title="Clicks by destination version" headingLevel={3}>
                <ol className={s.versionList}>
                  {data.versions.map((v) => {
                    const h = history.find((x) => x.version === v.version);
                    return (
                      <li key={v.version}>
                        <span className={s.versionTag}>v{v.version}</span>
                        <span className={s.versionUrl} title={h?.url}>
                          {h?.url ?? "—"}
                        </span>
                        <span className={s.versionClicks}>{formatInt(v.clicks)}</span>
                      </li>
                    );
                  })}
                </ol>
              </Panel>
            )}
          </div>
        </>
      )}
    </section>
  );
}
