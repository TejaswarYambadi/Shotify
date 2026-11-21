import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { ApiError, errorMessage } from "../../shared/api/client";
import { Button } from "../../shared/ui/Button";
import { Field } from "../../shared/ui/Field";
import { Notice } from "../../shared/ui/Feedback";
import { authApi } from "./api";
import { AuthLayout } from "./AuthLayout";
import s from "./auth.module.css";
import { focusFirstError } from "../../shared/ui/focus";

// Mirrors backend RegisterIn: name 1-100 (trimmed), password 8-128. Server re-validates.
export function validateRegistration(name: string, email: string, password: string): Record<string, string> {
  const out: Record<string, string> = {};
  if (!name.trim()) out.name = "Enter your name.";
  else if (name.trim().length > 100) out.name = "Use 100 characters or fewer.";
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) out.email = "Enter a valid email address.";
  if (password.length < 8) out.password = "Use at least 8 characters.";
  else if (password.length > 128) out.password = "Use 128 characters or fewer.";
  return out;
}

export function RegisterPage() {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError(null);
    const local = validateRegistration(name, email, password);
    setFields(local);
    focusFirstError(form);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      await authApi.register(name, email, password);
      // Same 202 whether or not the email existed (A2): no auto-login, go to login.
      navigate("/login", { replace: true, state: { reason: "registered", email: email.trim() } });
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        setFields(err.fields());
        focusFirstError(form);
        setError("Check the highlighted fields.");
      } else {
        setError(errorMessage(err));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout>
      <form className={s.form} onSubmit={submit} noValidate>
        <div className={s.formHead}>
          <h2>Create your account</h2>
          <p>Free, and it takes under a minute.</p>
        </div>

        {error && <Notice tone="error">{error}</Notice>}

        <div className={s.fields}>
          <Field
            label="Name"
            name="name"
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            error={fields.name}
            maxLength={100}
            autoFocus
          />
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
          />
          <Field
            label="Password"
            type="password"
            name="new-password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={fields.password}
            hint="At least 8 characters."
            maxLength={128}
          />
        </div>

        <Button type="submit" variant="primary" className={s.submit} loading={busy}>
          {busy ? "Creating account…" : "Create account"}
        </Button>

        <p className={s.switch}>
          Already have an account? <Link to="/login">Log in</Link>
        </p>
      </form>
    </AuthLayout>
  );
}
