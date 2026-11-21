import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "../../app/auth";
import { ApiError, errorMessage } from "../../shared/api/client";
import { formatDate } from "../../shared/format";
import { Button } from "../../shared/ui/Button";
import { Field } from "../../shared/ui/Field";
import { Notice, PageHeader, Panel } from "../../shared/ui/Feedback";
import { Dialog, DialogActions, useToast } from "../../shared/ui/Overlay";
import { authApi, type Me } from "./api";
import s from "./settings.module.css";
import { focusFirstError } from "../../shared/ui/focus";

export function SettingsPage() {
  const { user } = useAuth();
  if (!user) return null;
  if (user.status === "pending_deletion") return <PendingDeletion user={user} />;

  return (
    <>
      <PageHeader title="Settings" lead="Your account details, password and account deletion." />
      <div className={s.stack}>
        <Profile user={user} />
        <ChangePassword />
        <DeleteAccount />
      </div>
    </>
  );
}

function Profile({ user }: { user: Me }) {
  return (
    <Panel title="Profile" sub="Name and email can't be changed in this version.">
      <dl className={s.details}>
        <div>
          <dt>Name</dt>
          <dd>{user.name}</dd>
        </div>
        <div>
          <dt>Email</dt>
          <dd>{user.email}</dd>
        </div>
      </dl>
    </Panel>
  );
}

function ChangePassword() {
  const toast = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError(null);
    const local: Record<string, string> = {};
    if (!current) local.current_password = "Enter your current password.";
    if (next.length < 8) local.new_password = "Use at least 8 characters.";
    else if (next.length > 128) local.new_password = "Use 128 characters or fewer.";
    if (confirm !== next) local.confirm = "The passwords don't match.";
    setFields(local);
    focusFirstError(form);
    if (Object.keys(local).length) return;

    setBusy(true);
    try {
      await authApi.changePassword(current, next);
      setCurrent("");
      setNext("");
      setConfirm("");
      toast("Password changed. Other sessions were logged out.");
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        setFields(err.fields());
        focusFirstError(form);
      }
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Change password" sub="This keeps you logged in here and logs out every other device.">
      <form className={s.form} onSubmit={submit} noValidate>
        {error && <Notice tone="error">{error}</Notice>}
        <Field
          label="Current password"
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          error={fields.current_password}
        />
        <div className={s.pair}>
          <Field
            label="New password"
            type="password"
            autoComplete="new-password"
            value={next}
            onChange={(e) => setNext(e.target.value)}
            error={fields.new_password}
            hint="At least 8 characters."
            maxLength={128}
          />
          <Field
            label="Confirm new password"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            error={fields.confirm}
            maxLength={128}
          />
        </div>
        <div>
          <Button type="submit" variant="primary" loading={busy}>
            Change password
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function DeleteAccount() {
  const { clear } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirmDelete(e: FormEvent) {
    e.preventDefault();
    if (!password) {
      setError("Enter your password to confirm.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await authApi.requestDeletion(password);
      // Every session is revoked server-side and the cookie cleared.
      clear("logged_out");
      navigate("/login", { replace: true, state: { reason: "deleted" } });
    } catch (err) {
      setError(errorMessage(err));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Delete account">
      <div className={s.danger}>
        <p className={s.dangerText}>
          Your links stop working right away. You have 30 days to change your mind by logging in; after that, your
          account, links and click data are permanently removed.
        </p>
        <Button variant="danger" onClick={() => setOpen(true)}>
          Delete account
        </Button>
      </div>

      <Dialog
        open={open}
        onClose={() => {
          setOpen(false);
          setPassword("");
          setError(null);
        }}
        title="Delete your account?"
        description="All your short links stop redirecting immediately. You can restore the account by logging in within 30 days."
      >
        <form className={s.form} onSubmit={confirmDelete} noValidate>
          {error && <Notice tone="error">{error}</Notice>}
          <Field
            label="Password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoFocus
          />
          <DialogActions>
            <Button onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" variant="danger" loading={busy}>
              Delete account
            </Button>
          </DialogActions>
        </form>
      </Dialog>
    </Panel>
  );
}

function PendingDeletion({ user }: { user: Me }) {
  const { refresh, logout } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function restore() {
    setBusy(true);
    setError(null);
    try {
      await authApi.cancelDeletion();
      await refresh();
      toast("Your account is restored.");
      navigate("/", { replace: true });
    } catch (err) {
      setError(
        err instanceof ApiError && err.code === "deletion_window_expired"
          ? "The 30-day restore window has passed, so this account can't be restored."
          : errorMessage(err),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={s.pending}>
      <PageHeader title="Your account is scheduled for deletion" />
      <Panel>
        <div className={s.form}>
          <p>
            {user.deletion_scheduled_for ? (
              <>
                It will be permanently deleted on <strong>{formatDate(user.deletion_scheduled_for)}</strong>.
              </>
            ) : (
              <>It will be permanently deleted at the end of the 30-day window.</>
            )}{" "}
            Until then your short links don't redirect. Restore the account to bring everything back as it was.
          </p>
          {error && <Notice tone="error">{error}</Notice>}
          <div className={s.actions}>
            <Button variant="primary" loading={busy} onClick={restore}>
              Restore my account
            </Button>
            <Button
              variant="ghost"
              onClick={async () => {
                await logout().catch(() => undefined);
                navigate("/login", { replace: true });
              }}
            >
              Log out
            </Button>
          </div>
        </div>
      </Panel>
    </div>
  );
}
