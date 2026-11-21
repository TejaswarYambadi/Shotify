import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { useAuth } from "../../app/auth";
import { ApiError, errorMessage } from "../../shared/api/client";
import { Button } from "../../shared/ui/Button";
import { Field } from "../../shared/ui/Field";
import { Notice } from "../../shared/ui/Feedback";
import { authApi } from "./api";
import { AuthLayout } from "./AuthLayout";
import s from "./auth.module.css";
import { focusFirstError } from "../../shared/ui/focus";

interface LocationState {
  from?: string;
  reason?: "expired" | "logged_out" | "registered" | "deleted";
  email?: string;
}

const NOTICES: Record<string, string> = {
  expired: "Your session has ended. Log in again to continue.",
  logged_out: "You've been logged out.",
  registered: "Registration received. Log in to continue.",
  deleted: "Your account is scheduled for deletion. Log in within 30 days to cancel it.",
};

export function LoginPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { setUser } = useAuth();
  const st = (location.state ?? {}) as LocationState;

  const [email, setEmail] = useState(st.email ?? "");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError(null);
    setFields({});
    const local: Record<string, string> = {};
    if (!email.trim()) local.email = "Enter your email address.";
    if (!password) local.password = "Enter your password.";
    if (Object.keys(local).length) {
      setFields(local);
      focusFirstError(form);
      return;
    }
    setBusy(true);
    try {
      const me = await authApi.login(email, password);
      setUser(me);
      const dest = me.status === "pending_deletion" ? "/settings" : st.from && st.from !== "/login" ? st.from : "/";
      navigate(dest, { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        setFields(err.fields());
        focusFirstError(form);
      }
      // 401 invalid_credentials is deliberately generic (same for unknown email,
      // wrong password, suspended): show the server's text as-is.
      setError(errorMessage(err));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  const notice = st.reason ? NOTICES[st.reason] : null;

  return (
    <AuthLayout>
      <form className={s.form} onSubmit={submit} noValidate>
        <div className={s.formHead}>
          <h2>Log in</h2>
          <p>Welcome back. Your links are where you left them.</p>
        </div>

        {notice && !error && <Notice tone={st.reason === "registered" ? "success" : "info"}>{notice}</Notice>}
        {error && <Notice tone="error">{error}</Notice>}

        <div className={s.fields}>
          <Field
            label="Email"
            type="email"
            name="email"
            autoComplete="email"
            inputMode="email"
            spellCheck={false}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={fields.email}
            autoFocus
          />
          <Field
            label="Password"
            type="password"
            name="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={fields.password}
          />
        </div>

        <Button type="submit" variant="primary" className={s.submit} loading={busy}>
          {busy ? "Logging in…" : "Log in"}
        </Button>

        <p className={s.switch}>
          New to LinkForge? <Link to="/register">Create an account</Link>
        </p>
      </form>
    </AuthLayout>
  );
}
