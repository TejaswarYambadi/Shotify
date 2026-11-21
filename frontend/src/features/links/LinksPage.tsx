import { useCallback, useEffect, useRef, useState } from "react";
import { Link as RouterLink, useSearchParams } from "react-router";
import { analyticsApi } from "../analytics/api";
import { errorMessage, isAbort } from "../../shared/api/client";
import { daysLeft, displayUrl, formatDate, formatInt } from "../../shared/format";
import { Button, ButtonLink } from "../../shared/ui/Button";
import { EmptyState, ErrorState, PageHeader, Segmented, Skeleton, StatusBadge } from "../../shared/ui/Feedback";
import { IconEdit, IconPlus, IconRestore, IconSearch, IconTrash } from "../../shared/ui/Icons";
import { CopyButton, useToast } from "../../shared/ui/Overlay";
import { linksApi, type Link } from "./api";
import { DeleteLinkDialog, EditLinkDialog, restoreLink } from "./LinkDialogs";
import { rememberHost } from "./publicHost";
import s from "./links.module.css";

const PAGE_SIZE = 20;
type View = "active" | "deleted";

export function LinksPage() {
  const [params, setParams] = useSearchParams();
  const view: View = params.get("status") === "deleted" ? "deleted" : "active";
  const q = params.get("q") ?? "";
  const [search, setSearch] = useState(q);

  const [items, setItems] = useState<Link[]>([]);
  const [clicks, setClicks] = useState<Map<string, number>>(new Map());
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Link | null>(null);
  const [deleting, setDeleting] = useState<Link | null>(null);
  const [restoringId, setRestoringId] = useState<string | null>(null);
  const toast = useToast();
  const reqId = useRef(0);

  // Debounce typing into the ?q= search param (shareable, survives reload).
  useEffect(() => {
    if (search === q) return;
    const t = window.setTimeout(() => {
      const next = new URLSearchParams(params);
      if (search.trim()) next.set("q", search.trim());
      else next.delete("q");
      setParams(next, { replace: true });
    }, 300);
    return () => window.clearTimeout(t);
  }, [search, q, params, setParams]);

  const loadClicks = useCallback(async (links: Link[], signal?: AbortSignal) => {
    if (links.length === 0) return;
    try {
      const m = await analyticsApi.summaries(
        links.map((l) => l.id),
        signal,
      );
      setClicks((prev) => new Map([...prev, ...m]));
    } catch {
      /* clicks column falls back to "—"; the table itself is still useful */
    }
  }, []);

  const load = useCallback(
    async (signal: AbortSignal) => {
      const id = ++reqId.current;
      setLoading(true);
      setError(null);
      try {
        const page = await linksApi.list({ status: view, q, limit: PAGE_SIZE }, signal);
        if (id !== reqId.current) return;
        rememberHost(page.items[0]);
        setItems(page.items);
        setCursor(page.next_cursor);
        setClicks(new Map());
        void loadClicks(page.items, signal);
      } catch (e) {
        if (!isAbort(e)) setError(errorMessage(e));
      } finally {
        if (id === reqId.current) setLoading(false);
      }
    },
    [view, q, loadClicks],
  );

  useEffect(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  async function loadMore() {
    if (!cursor) return;
    setLoadingMore(true);
    try {
      const page = await linksApi.list({ status: view, q, limit: PAGE_SIZE, cursor });
      setItems((prev) => [...prev, ...page.items]);
      setCursor(page.next_cursor);
      void loadClicks(page.items);
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setLoadingMore(false);
    }
  }

  function setView(v: View) {
    const next = new URLSearchParams(params);
    if (v === "deleted") next.set("status", "deleted");
    else next.delete("status");
    setParams(next);
  }

  async function restore(link: Link) {
    setRestoringId(link.id);
    const res = await restoreLink(link);
    setRestoringId(null);
    if (res.ok) {
      setItems((prev) => prev.filter((l) => l.id !== link.id));
      toast("Link restored. It redirects again.");
    } else {
      toast(res.message, "error");
    }
  }

  const filtered = q.length > 0;

  return (
    <>
      <PageHeader
        title="My links"
        lead="Search, edit and manage every link you've made."
        actions={
          <ButtonLink to="/links/new" variant="primary">
            <IconPlus /> Create link
          </ButtonLink>
        }
      />

      <div className={s.toolbar}>
        <label className={s.search}>
          <IconSearch className={s.searchIcon} />
          <span className="visually-hidden">Search links</span>
          <input
            type="search"
            className={s.searchInput}
            name="q"
            autoComplete="off"
            placeholder="Search by code, title or destination…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            maxLength={200}
          />
        </label>
        <Segmented<View>
          label="Show links"
          value={view}
          onChange={setView}
          options={[
            { value: "active", label: "Active" },
            { value: "deleted", label: "Deleted" },
          ]}
        />
      </div>

      {error ? (
        <ErrorState message={error} onRetry={() => void load(new AbortController().signal)} />
      ) : loading ? (
        <TableSkeleton />
      ) : items.length === 0 ? (
        filtered ? (
          <EmptyState title={`No links match “${q}”`}>Try a different word, or clear the search.</EmptyState>
        ) : view === "deleted" ? (
          <EmptyState title="Nothing in Deleted">Links you delete stay here for 30 days, so you can restore them.</EmptyState>
        ) : (
          <EmptyState
            title="Shorten your first link"
            action={
              <ButtonLink to="/links/new" variant="primary">
                <IconPlus /> Create link
              </ButtonLink>
            }
          >
            Paste any long URL and get a short link you can share, edit and track.
          </EmptyState>
        )
      ) : (
        <>
          <div className={s.tableWrap}>
            <table className={s.table}>
              <caption className="visually-hidden">
                {view === "deleted" ? "Deleted links" : "Your links"}, newest first
              </caption>
              <thead>
                <tr>
                  <th scope="col">Short link</th>
                  <th scope="col">Destination</th>
                  <th scope="col" className={s.num}>
                    Clicks <span className={s.thSub}>30d</span>
                  </th>
                  <th scope="col">Status</th>
                  <th scope="col">{view === "deleted" ? "Deleted" : "Created"}</th>
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((link) => (
                  <Row
                    key={link.id}
                    link={link}
                    clicks={clicks.get(link.id)}
                    view={view}
                    restoring={restoringId === link.id}
                    onEdit={() => setEditing(link)}
                    onDelete={() => setDeleting(link)}
                    onRestore={() => void restore(link)}
                  />
                ))}
              </tbody>
            </table>
          </div>
          <div className={s.pager}>
            <span className={s.pagerCount}>
              {cursor
                ? `Showing the newest ${formatInt(items.length)}`
                : `All ${formatInt(items.length)} ${items.length === 1 ? "link" : "links"} shown`}
            </span>
            {cursor && (
              <Button onClick={loadMore} loading={loadingMore}>
                Load more
              </Button>
            )}
          </div>
        </>
      )}

      <EditLinkDialog
        link={editing}
        onClose={() => setEditing(null)}
        onSaved={(u) => {
          setItems((prev) => prev.map((l) => (l.id === u.id ? u : l)));
          setEditing(null);
          toast("Link updated.");
        }}
      />
      <DeleteLinkDialog
        link={deleting}
        onClose={() => setDeleting(null)}
        onDeleted={(d) => {
          setItems((prev) => prev.filter((l) => l.id !== d.id));
          setDeleting(null);
          toast("Link deleted. Restore it from Deleted within 30 days.");
        }}
      />
    </>
  );
}

function Row({
  link,
  clicks,
  view,
  restoring,
  onEdit,
  onDelete,
  onRestore,
}: {
  link: Link;
  clicks: number | undefined;
  view: View;
  restoring: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onRestore: () => void;
}) {
  const left = link.deleted_at ? daysLeft(link.deleted_at, 30) : 0;
  return (
    <tr>
      <td data-label="Short link">
        <RouterLink to={`/links/${link.id}`} className={s.codeLink} translate="no">
          <span className={s.codeSlash}>/</span>
          {link.code}
        </RouterLink>
        {link.title && <span className={s.rowTitle}>{link.title}</span>}
      </td>
      <td data-label="Destination" className={s.destCell}>
        <span className={s.dest} title={link.destination_url} translate="no">
          {displayUrl(link.destination_url)}
        </span>
      </td>
      <td data-label="Clicks (30d)" className={s.num}>
        {clicks === undefined ? <span className={s.muted}>—</span> : formatInt(clicks)}
      </td>
      <td data-label="Status">
        <StatusBadge status={link.status} />
      </td>
      <td data-label={view === "deleted" ? "Deleted" : "Created"} className={s.dateCell}>
        {formatDate(view === "deleted" && link.deleted_at ? link.deleted_at : link.created_at)}
        {view === "deleted" && (
          <span className={s.rowTitle}>{left > 0 ? `${left} day${left === 1 ? "" : "s"} left to restore` : "Restore window ended"}</span>
        )}
      </td>
      <td className={s.actions}>
        {view === "deleted" ? (
          left > 0 && (
            <Button size="sm" onClick={onRestore} loading={restoring}>
              {!restoring && <IconRestore />} Restore
            </Button>
          )
        ) : (
          <>
            <CopyButton text={link.short_url} label="Copy short link" size="sm" iconOnly variant="ghost" />
            {link.status !== "disabled" && (
              <Button size="sm" variant="ghost" iconOnly aria-label={`Edit ${link.code}`} title="Edit" onClick={onEdit}>
                <IconEdit />
              </Button>
            )}
            <Button size="sm" variant="ghost" iconOnly aria-label={`Delete ${link.code}`} title="Delete" onClick={onDelete}>
              <IconTrash />
            </Button>
          </>
        )}
      </td>
    </tr>
  );
}

function TableSkeleton() {
  return (
    <div className={s.tableWrap} aria-busy="true" aria-label="Loading links">
      <div className={s.skeletonRows}>
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className={s.skeletonRow}>
            <Skeleton width="18%" />
            <Skeleton width="36%" />
            <Skeleton width="8%" />
            <Skeleton width="10%" />
            <Skeleton width="12%" />
          </div>
        ))}
      </div>
    </div>
  );
}
