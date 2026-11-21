import { useCallback, useEffect, useState } from "react";
import { Link as RouterLink } from "react-router";
import { useAuth } from "../../app/auth";
import { errorMessage, isAbort } from "../../shared/api/client";
import { displayUrl, formatDate, formatInt, sumDaily } from "../../shared/format";
import { ButtonLink } from "../../shared/ui/Button";
import { EmptyState, ErrorState, PageHeader, Panel, Skeleton, StatusBadge } from "../../shared/ui/Feedback";
import { IconPlus } from "../../shared/ui/Icons";
import { CopyButton } from "../../shared/ui/Overlay";
import { analyticsApi, type DailyPoint } from "../analytics/api";
import { DailyChart } from "../analytics/charts";
import { linksApi, type Link } from "../links/api";
import { rememberHost } from "../links/publicHost";
import s from "./dashboard.module.css";

const TOP_N = 5;

interface Overview {
  links: Link[]; // active + disabled (not deleted), newest first
  truncated: boolean;
  deletedCount: number;
  clicks: Map<string, number>;
  activity: DailyPoint[] | null; // summed daily series of the top links; null if none clicked
  activityLinks: number;
}

async function loadOverview(signal: AbortSignal): Promise<Overview> {
  // No count or account-level analytics endpoints exist: page through links, then
  // ask link-summaries (100 ids per call) for 30-day clicks.
  const [{ items: links, truncated }, deleted] = await Promise.all([
    linksApi.listAll("active", signal),
    linksApi.list({ status: "deleted", limit: 100 }, signal),
  ]);
  const clicks = await analyticsApi.summaries(
    links.map((l) => l.id),
    signal,
  );
  const top = [...links]
    .filter((l) => (clicks.get(l.id) ?? 0) > 0)
    .sort((a, b) => (clicks.get(b.id) ?? 0) - (clicks.get(a.id) ?? 0))
    .slice(0, TOP_N);
  const series = await Promise.all(top.map((l) => analyticsApi.forLink(l.id, "30d", false, signal)));
  return {
    links,
    truncated,
    deletedCount: deleted.items.length + (deleted.next_cursor ? 1 : 0),
    clicks,
    activity: series.length ? sumDaily(series.map((r) => r.daily)) : null,
    activityLinks: series.length,
  };
}

export function DashboardPage() {
  const { user } = useAuth();
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (signal: AbortSignal) => {
    setError(null);
    setData(null);
    try {
      const o = await loadOverview(signal);
      rememberHost(o.links[0]);
      setData(o);
    } catch (e) {
      if (!isAbort(e)) setError(errorMessage(e));
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  const firstName = user?.name.split(/\s+/)[0] ?? "";
  const header = (
    <PageHeader
      title={firstName ? `Hello, ${firstName}` : "Dashboard"}
      lead="How your links performed over the last 30 days."
      actions={
        <ButtonLink to="/links/new" variant="primary">
          <IconPlus /> Create link
        </ButtonLink>
      }
    />
  );

  if (error) {
    return (
      <>
        {header}
        <ErrorState message={error} onRetry={() => void load(new AbortController().signal)} />
      </>
    );
  }

  if (data && data.links.length === 0) {
    return (
      <>
        {header}
        <EmptyState
          title="Shorten your first link"
          action={
            <ButtonLink to="/links/new" variant="primary">
              <IconPlus /> Create link
            </ButtonLink>
          }
        >
          Paste any long URL to get a short link you can share. Clicks, countries, devices and referrers show up here
          as people use it.
        </EmptyState>
      </>
    );
  }

  const totalClicks = data ? [...data.clicks.values()].reduce((a, b) => a + b, 0) : 0;
  const activeCount = data ? data.links.filter((l) => l.status === "active").length : 0;
  const disabledCount = data ? data.links.length - activeCount : 0;
  const ranked = data
    ? [...data.links]
        .sort((a, b) => (data.clicks.get(b.id) ?? 0) - (data.clicks.get(a.id) ?? 0))
        .slice(0, TOP_N)
    : [];
  const topMax = ranked.length ? Math.max(1, data?.clicks.get(ranked[0].id) ?? 0) : 1;

  return (
    <>
      {header}

      <dl className={s.strip} aria-busy={!data}>
        <Figure label="Clicks, last 30 days" value={data ? formatInt(totalClicks) : null} big />
        <Figure label="Links" value={data ? `${formatInt(data.links.length)}${data.truncated ? "+" : ""}` : null} />
        <Figure
          label="Active"
          value={data ? formatInt(activeCount) : null}
          note={disabledCount > 0 ? `${formatInt(disabledCount)} disabled by an operator` : undefined}
        />
        <Figure
          label="In Deleted"
          value={data ? (data.deletedCount > 100 ? "100+" : formatInt(data.deletedCount)) : null}
          note={data && data.deletedCount > 0 ? "Restorable for 30 days" : undefined}
        />
      </dl>

      <div className={s.grid}>
        <div className={s.activity}>
          <Panel
            title="Click activity"
            sub={
              data?.activity
                ? `Daily clicks across your ${data.activityLinks === 1 ? "most-clicked link" : `${data.activityLinks} most-clicked links`}, UTC, bots excluded`
                : "Daily clicks, last 30 days"
            }
          >
            {!data ? (
              <Skeleton height={240} />
            ) : data.activity ? (
              <DailyChart
                data={data.activity}
                label={`Daily clicks across your ${data.activityLinks === 1 ? "most-clicked link" : `${data.activityLinks} most-clicked links`}, last 30 days`}
              />
            ) : (
              <p className={s.quiet}>No clicks in the last 30 days yet. Share a link and activity appears here.</p>
            )}
          </Panel>
        </div>

        <Panel title="Top links" sub="By clicks in the last 30 days">
          {!data ? (
            <ListSkeleton />
          ) : (
            <ol className={s.topList}>
              {ranked.map((l) => {
                const n = data.clicks.get(l.id) ?? 0;
                return (
                  <li key={l.id}>
                    <div className={s.topRow}>
                      <RouterLink to={`/links/${l.id}`} className={s.code}>
                        <span className={s.slash}>/</span>
                        {l.code}
                      </RouterLink>
                      <span className={s.topValue}>{formatInt(n)}</span>
                    </div>
                    <span className={s.track} aria-hidden="true">
                      <span className={s.fill} style={{ width: `${n === 0 ? 0 : Math.max(3, (n / topMax) * 100)}%` }} />
                    </span>
                  </li>
                );
              })}
            </ol>
          )}
        </Panel>

        <div className={s.recent}>
          <Panel
            title="Recent links"
            actions={
              <RouterLink to="/links" className={s.allLink}>
                View all links
              </RouterLink>
            }
            bodyClassName={false}
          >
            {!data ? (
              <div className={s.recentSkeleton}>
                <ListSkeleton />
              </div>
            ) : (
              <ul className={s.recentList}>
                {data.links.slice(0, TOP_N).map((l) => (
                  <li key={l.id} className={s.recentItem}>
                    <div className={s.recentMain}>
                      <RouterLink to={`/links/${l.id}`} className={s.code}>
                        <span className={s.slash}>/</span>
                        {l.code}
                      </RouterLink>
                      <span className={s.recentDest}>{l.title ?? displayUrl(l.destination_url)}</span>
                    </div>
                    <span className={s.recentMeta}>
                      {l.status !== "active" && <StatusBadge status={l.status} />}
                      <span className={s.recentDate}>{formatDate(l.created_at)}</span>
                      <span className={s.recentClicks}>
                        {formatInt(data.clicks.get(l.id) ?? 0)} {(data.clicks.get(l.id) ?? 0) === 1 ? "click" : "clicks"}
                      </span>
                      <CopyButton text={l.short_url} label="Copy short link" size="sm" iconOnly variant="ghost" />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}

function Figure({ label, value, note, big }: { label: string; value: string | null; note?: string; big?: boolean }) {
  return (
    <div className={big ? s.figureBig : undefined}>
      <dt>{label}</dt>
      <dd className={s.figureValue}>{value === null ? <Skeleton width={64} height={28} /> : value}</dd>
      {note && <dd className={s.figureNote}>{note}</dd>}
    </div>
  );
}

function ListSkeleton() {
  return (
    <div className={s.listSkeleton}>
      {Array.from({ length: 4 }, (_, i) => (
        <Skeleton key={i} height={14} width={`${85 - i * 12}%`} />
      ))}
    </div>
  );
}
