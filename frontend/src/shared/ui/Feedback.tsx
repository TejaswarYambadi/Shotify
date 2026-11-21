// Notices, badges, skeletons, empty and error states, segmented control, panels.
import type { ReactNode } from "react";
import type { LinkStatus } from "../../features/links/api";
import { Button, cx } from "./Button";
import { IconAlert, IconCheck, IconInfo } from "./Icons";
import s from "./ui.module.css";

type Tone = "info" | "error" | "warning" | "success";

export function Notice({ tone = "info", children, role }: { tone?: Tone; children: ReactNode; role?: "alert" | "status" }) {
  const Icon = tone === "success" ? IconCheck : tone === "info" ? IconInfo : IconAlert;
  return (
    <div
      className={cx(
        s.notice,
        tone === "error" && s.noticeError,
        tone === "warning" && s.noticeWarning,
        tone === "success" && s.noticeSuccess,
      )}
      role={role ?? (tone === "error" ? "alert" : "status")}
    >
      <Icon className={s.noticeIcon} />
      <div className={s.noticeBody}>{children}</div>
    </div>
  );
}

const STATUS_LABEL: Record<LinkStatus, string> = { active: "Active", deleted: "Deleted", disabled: "Disabled" };
const STATUS_CLASS: Record<LinkStatus, string> = {
  active: s.badgeActive,
  deleted: s.badgeDeleted,
  disabled: s.badgeDisabled,
};

export function StatusBadge({ status }: { status: LinkStatus }) {
  return <span className={cx(s.badge, STATUS_CLASS[status])}>{STATUS_LABEL[status]}</span>;
}

export function Skeleton({ width = "100%", height = 14, className }: { width?: number | string; height?: number; className?: string }) {
  return <span className={cx(s.skeleton, className)} style={{ width, height }} aria-hidden="true" />;
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className={s.empty}>
      <p className={s.emptyTitle}>{title}</p>
      {children && <p className={s.emptyText}>{children}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Notice tone="error">
      <span>{message}</span>
      {onRetry && (
        <span>
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        </span>
      )}
    </Notice>
  );
}

export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
}) {
  // radiogroup semantics with roving arrow-key focus
  const idx = options.findIndex((o) => o.value === value);
  return (
    <div className={s.segmented} role="radiogroup" aria-label={label}>
      {options.map((o, i) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          tabIndex={i === idx ? 0 : -1}
          className={s.segment}
          onClick={() => onChange(o.value)}
          onKeyDown={(e) => {
            const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
            if (!step) return;
            e.preventDefault();
            const next = options[(i + step + options.length) % options.length];
            onChange(next.value);
            const parent = e.currentTarget.parentElement;
            requestAnimationFrame(() => (parent?.querySelector('[aria-checked="true"]') as HTMLElement | null)?.focus());
          }}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Panel({
  title,
  sub,
  actions,
  children,
  bodyClassName,
  headingLevel = 2,
}: {
  title?: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  bodyClassName?: string | false;
  headingLevel?: 2 | 3;
}) {
  const H = headingLevel === 2 ? "h2" : "h3";
  return (
    <section className={s.panel}>
      {(title || actions) && (
        <header className={s.panelHeader}>
          <div>
            {title && <H className={s.panelTitle}>{title}</H>}
            {sub && <p className={s.panelSub}>{sub}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className={bodyClassName === false ? undefined : cx(s.panelBody, bodyClassName)}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, lead, actions }: { title: string; lead?: ReactNode; actions?: ReactNode }) {
  return (
    <header className={s.pageHeader}>
      <div>
        <h1>{title}</h1>
        {lead && <p className={s.pageLead}>{lead}</p>}
      </div>
      {actions}
    </header>
  );
}
