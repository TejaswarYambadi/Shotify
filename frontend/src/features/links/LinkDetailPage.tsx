import { useCallback, useEffect, useState } from "react";
import { Link as RouterLink, useParams } from "react-router";
import { ApiError, errorMessage, isAbort } from "../../shared/api/client";
import { daysLeft, formatDate, formatDateTime } from "../../shared/format";
import { Button, ButtonLink } from "../../shared/ui/Button";
import { EmptyState, ErrorState, Notice, Panel, Skeleton, StatusBadge } from "../../shared/ui/Feedback";
import { IconArrowLeft, IconEdit, IconRestore, IconTrash } from "../../shared/ui/Icons";
import { ShortLinkToken, useToast } from "../../shared/ui/Overlay";
import { AnalyticsPanel } from "../analytics/AnalyticsPanel";
import { linksApi, type DestinationVersion, type Link } from "./api";
import { DeleteLinkDialog, EditLinkDialog, restoreLink } from "./LinkDialogs";
import s from "./detail.module.css";

export function LinkDetailPage() {
  const { id = "" } = useParams();
  const toast = useToast();
  const [link, setLink] = useState<Link | null>(null);
  const [history, setHistory] = useState<DestinationVersion[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "notfound" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [restoring, setRestoring] = useState(false);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      setState("loading");
      try {
        const [l, h] = await Promise.all([linksApi.get(id, signal), linksApi.history(id, signal)]);
        setLink(l);
        setHistory(h.items);
        setState("ready");
      } catch (e) {
        if (isAbort(e)) return;
        if (e instanceof ApiError && e.status === 404) setState("notfound");
        else {
          setError(errorMessage(e));
          setState("error");
        }
      }
    },
    [id],
  );

  useEffect(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  const back = (
    <RouterLink to="/links" className={s.back}>
      <IconArrowLeft /> My links
    </RouterLink>
  );

  if (state === "loading") {
    return (
      <div className={s.page} aria-busy="true">
        {back}
        <Skeleton width="40%" height={30} />
        <Skeleton height={76} />
        <Skeleton height={260} />
      </div>
    );
  }
  if (state === "notfound") {
    return (
      <div className={s.page}>
        {back}
        <EmptyState title="Link not found" action={<ButtonLink to="/links">Back to My links</ButtonLink>}>
          It may have been permanently removed, or it belongs to another account.
        </EmptyState>
      </div>
    );
  }
  if (state === "error" || !link) {
    return (
      <div className={s.page}>
        {back}
        <ErrorState message={error ?? "Something went wrong."} onRetry={() => void load()} />
      </div>
    );
  }

  const left = link.deleted_at ? daysLeft(link.deleted_at, 30) : 0;

  async function restore() {
    if (!link) return;
    setRestoring(true);
    const res = await restoreLink(link);
    setRestoring(false);
    if (res.ok) {
      setLink(res.link);
      toast("Link restored. It redirects again.");
    } else toast(res.message, "error");
  }

  return (
    <div className={s.page}>
      {back}

      <header className={s.header}>
        <div className={s.titleRow}>
          <h1 className={s.title}>{link.title ?? link.code}</h1>
          <StatusBadge status={link.status} />
        </div>
        <div className={s.headerActions}>
          {link.status === "active" && (
            <>
              <Button onClick={() => setEditing(true)}>
                <IconEdit /> Edit
              </Button>
              <Button variant="ghost" onClick={() => setDeleting(true)}>
                <IconTrash /> Delete
              </Button>
            </>
          )}
          {link.status === "disabled" && !link.deleted_at && (
            <Button variant="ghost" onClick={() => setDeleting(true)}>
              <IconTrash /> Delete
            </Button>
          )}
          {link.status === "deleted" && left > 0 && (
            <Button variant="primary" onClick={restore} loading={restoring}>
              {!restoring && <IconRestore />} Restore
            </Button>
          )}
        </div>
      </header>

      {link.status === "disabled" && (
        <Notice tone="warning">
          An operator disabled this link, so it doesn't redirect and can't be edited. Contact support if you think this
          is a mistake.
        </Notice>
      )}
      {link.status === "deleted" && (
        <Notice tone="warning">
          {left > 0
            ? `This link is deleted and doesn't redirect. You can restore it for ${left} more day${left === 1 ? "" : "s"}.`
            : "This link is deleted and its 30-day restore window has passed. It will be removed permanently."}
        </Notice>
      )}

      <ShortLinkToken shortUrl={link.short_url} code={link.code} large canOpen={link.status === "active"} />

      <dl className={s.meta}>
        <div className={s.metaWide}>
          <dt>Destination</dt>
          <dd>
            <a href={link.destination_url} target="_blank" rel="noopener noreferrer" className={s.destLink}>
              {link.destination_url}
            </a>
          </dd>
        </div>
        <div>
          <dt>Version</dt>
          <dd>v{link.destination_version}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{formatDate(link.created_at)}</dd>
        </div>
        <div>
          <dt>Alias</dt>
          <dd>{link.is_custom_alias ? "Custom" : "Generated"}</dd>
        </div>
      </dl>

      <AnalyticsPanel linkId={link.id} history={history} />

      <Panel title="Destination history" sub="Every change is kept. The short link never changes.">
        <ol className={s.history}>
          {[...history].sort((a, b) => b.version - a.version).map((v) => (
            <li key={v.version} className={s.historyItem}>
              <span className={s.historyVersion}>v{v.version}</span>
              <div className={s.historyBody}>
                <span className={s.historyUrl}>{v.url}</span>
                {v.previous_url && <span className={s.historyPrev}>was {v.previous_url}</span>}
              </div>
              <time className={s.historyTime} dateTime={v.created_at}>
                {formatDateTime(v.created_at)}
              </time>
            </li>
          ))}
        </ol>
      </Panel>

      <EditLinkDialog
        link={editing ? link : null}
        onClose={() => setEditing(false)}
        onSaved={async (u) => {
          setLink(u);
          setEditing(false);
          toast(u.destination_version !== link.destination_version ? `Destination updated to v${u.destination_version}.` : "Link updated.");
          try {
            setHistory((await linksApi.history(u.id)).items);
          } catch {
            /* history refresh is best-effort */
          }
        }}
      />
      <DeleteLinkDialog
        link={deleting ? link : null}
        onClose={() => setDeleting(false)}
        onDeleted={() => {
          setDeleting(false);
          toast("Link deleted. You can restore it for 30 days.");
          void load();
        }}
      />
    </div>
  );
}
