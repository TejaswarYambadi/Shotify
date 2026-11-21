// Dialog (native <dialog>: focus trap, Esc, inert background for free), toasts,
// copy button and the short-link token.
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { splitShortUrl } from "../format";
import { Button, cx } from "./Button";
import { IconCheck, IconCopy, IconExternal } from "./Icons";
import s from "./ui.module.css";

/* ---------------- Dialog ---------------- */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: ReactNode;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descId = useId();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) {
      // Restore focus to the opener when the dialog closes.
      const opener = document.activeElement as HTMLElement | null;
      el.showModal();
      const restore = () => opener?.focus?.();
      el.addEventListener("close", restore, { once: true });
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  return (
    <dialog
      ref={ref}
      className={s.dialog}
      aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined}
      onCancel={(e) => {
        e.preventDefault(); // Esc: let React state drive closing
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose(); // backdrop click
      }}
    >
      {open && (
        <div className={s.dialogInner}>
          <div className={s.dialogHeader}>
            <h2 id={titleId}>{title}</h2>
            {description && (
              <p id={descId} className={s.dialogDescription}>
                {description}
              </p>
            )}
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}

export function DialogActions({ children }: { children: ReactNode }) {
  return <div className={s.dialogActions}>{children}</div>;
}

/* ---------------- Toasts ---------------- */
interface Toast {
  id: number;
  message: string;
  tone: "default" | "error";
}
const ToastContext = createContext<(message: string, tone?: Toast["tone"]) => void>(() => undefined);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);
  const push = useCallback((message: string, tone: Toast["tone"] = "default") => {
    const id = nextId.current++;
    setToasts((t) => [...t.slice(-2), { id, message, tone }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === "error" ? 6000 : 3500);
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className={s.toasts} role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={cx(s.toast, t.tone === "error" && s.toastError)}>
            {t.message}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);

/* ---------------- Copy ---------------- */
async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Clipboard API needs a secure context; plain http on a LAN host falls back here.
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {
      ok = false;
    }
    ta.remove();
    return ok;
  }
}

export function CopyButton({
  text,
  label = "Copy",
  variant = "secondary",
  size = "md",
  iconOnly = false,
}: {
  text: string;
  label?: string;
  variant?: "primary" | "secondary" | "ghost";
  size?: "md" | "sm";
  iconOnly?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const toast = useToast();
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  return (
    <Button
      variant={variant}
      size={size}
      iconOnly={iconOnly}
      aria-label={iconOnly ? `${label} ${text}` : undefined}
      title={iconOnly ? label : undefined}
      onClick={async () => {
        const ok = await copyText(text);
        if (ok) {
          setCopied(true);
          toast("Copied to clipboard");
          window.clearTimeout(timer.current);
          timer.current = window.setTimeout(() => setCopied(false), 1800);
        } else {
          toast("Couldn't copy. Select the link and copy it manually.", "error");
        }
      }}
    >
      {copied ? <IconCheck /> : <IconCopy />}
      {!iconOnly && (copied ? "Copied" : label)}
    </Button>
  );
}

/* ---------------- Short link token ---------------- */
export function ShortLinkToken({
  shortUrl,
  code,
  large = false,
  canOpen = true,
}: {
  shortUrl: string;
  code: string;
  large?: boolean;
  canOpen?: boolean;
}) {
  const { prefix } = splitShortUrl(shortUrl, code);
  return (
    <div className={cx(s.token, large && s.tokenLarge)}>
      <p className={s.tokenText} translate="no">
        <span className="visually-hidden">Short link: </span>
        <span className={s.tokenPrefix}>{prefix}</span>
        <span className={s.tokenCode}>{code}</span>
      </p>
      <div className={s.tokenActions}>
        <CopyButton text={shortUrl} label="Copy link" variant="primary" />
        {canOpen && (
          <a className={cx(s.button, s.secondary)} href={shortUrl} target="_blank" rel="noopener noreferrer">
            <IconExternal />
            Open
          </a>
        )}
      </div>
    </div>
  );
}
