import { useRef, useState, type FormEvent } from "react";
import { Link as RouterLink } from "react-router";
import { ApiError, errorMessage } from "../../shared/api/client";
import { ALIAS_RULE, displayUrl, normalizeAlias } from "../../shared/format";
import { Button, ButtonLink } from "../../shared/ui/Button";
import { Field } from "../../shared/ui/Field";
import { Notice, PageHeader } from "../../shared/ui/Feedback";
import { ShortLinkToken } from "../../shared/ui/Overlay";
import { linksApi, type Link } from "./api";
import { rememberHost, usePublicHost } from "./publicHost";
import { useAliasCheck } from "./useAliasCheck";
import s from "./links.module.css";
import { focusFirstError } from "../../shared/ui/focus";

/** Light client-side check; the backend is the authority (scheme, host, credentials, self-link). */
export function validateDestination(value: string): string | null {
  const v = value.trim();
  if (!v) return "Enter the URL people should land on.";
  if (v.length > 2048) return "URLs can be at most 2,048 characters.";
  if (!/^https?:\/\//i.test(v)) return "Start the URL with http:// or https://";
  return null;
}

export function CreateLinkPage() {
  const [destination, setDestination] = useState("");
  const [alias, setAlias] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [created, setCreated] = useState<Link | null>(null);
  const destRef = useRef<HTMLInputElement>(null);
  const aliasStatus = useAliasCheck(alias);
  const prefix = usePublicHost();

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError(null);
    const local: Record<string, string> = {};
    const destErr = validateDestination(destination);
    if (destErr) local.destination_url = destErr;
    if (aliasStatus.kind === "unavailable") local.alias = aliasStatus.message;
    setFields(local);
    focusFirstError(form);
    if (Object.keys(local).length) return;

    setBusy(true);
    try {
      const link = await linksApi.create({
        destination_url: destination.trim(),
        alias: alias.trim() ? normalizeAlias(alias) : null,
        title: title.trim() || null,
      });
      rememberHost(link);
      setCreated(link);
      setDestination("");
      setAlias("");
      setTitle("");
      setFields({});
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setFields({ alias: "That alias is already taken. Try another." });
        focusFirstError(form);
      } else if (err instanceof ApiError && err.status === 422) {
        setFields(err.fields());
        focusFirstError(form);
        setError(err.fieldErrors.length ? null : errorMessage(err));
      } else {
        setError(errorMessage(err));
      }
    } finally {
      setBusy(false);
    }
  }

  const aliasHint =
    aliasStatus.kind === "checking"
      ? "Checking availability…"
      : aliasStatus.kind === "unknown"
        ? aliasStatus.message
        : `Leave empty for a random code. ${ALIAS_RULE}`;

  return (
    <>
      <PageHeader title="Create a short link" lead="Paste a long URL. Add an alias if you want a memorable link." />

      <div className={s.createGrid}>
        <form className={s.createForm} onSubmit={submit} noValidate aria-describedby={error ? "create-error" : undefined}>
          {error && (
            <div id="create-error">
              <Notice tone="error">{error}</Notice>
            </div>
          )}
          <Field
            ref={destRef}
            label="Destination URL"
            type="url"
            inputMode="url"
            name="destination_url"
            placeholder="https://example.com/a/very/long/page"
            autoComplete="off"
            spellCheck={false}
            mono
            value={destination}
            onChange={(e) => setDestination(e.target.value)}
            error={fields.destination_url}
            maxLength={2048}
            autoFocus
          />
          <Field
            label="Custom alias"
            optional
            name="alias"
            prefix={prefix}
            placeholder="spring-sale"
            autoComplete="off"
            spellCheck={false}
            autoCapitalize="none"
            mono
            value={alias}
            onChange={(e) => setAlias(e.target.value)}
            error={fields.alias ?? (aliasStatus.kind === "unavailable" ? aliasStatus.message : null)}
            success={aliasStatus.kind === "available" && !fields.alias ? `${normalizeAlias(alias)} is available` : null}
            hint={aliasHint}
            maxLength={50}
          />
          <Field
            label="Title"
            optional
            name="title"
            placeholder="Spring campaign – newsletter"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            error={fields.title}
            hint="Only you see this. It helps you find the link later."
            maxLength={200}
          />
          <div className={s.formActions}>
            <Button type="submit" variant="primary" loading={busy}>
              {busy ? "Shortening…" : "Shorten link"}
            </Button>
          </div>
        </form>

        <aside className={s.createResult} aria-live="polite">
          {created ? (
            <div className={s.resultInner}>
              <p className={s.resultLabel}>Your short link is ready</p>
              <ShortLinkToken shortUrl={created.short_url} code={created.code} />
              <p className={s.resultDest}>
                Goes to <span className="mono">{displayUrl(created.destination_url)}</span>
              </p>
              <div className={s.resultActions}>
                <ButtonLink to={`/links/${created.id}`} size="sm">
                  View analytics
                </ButtonLink>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setCreated(null);
                    destRef.current?.focus();
                  }}
                >
                  Create another
                </Button>
              </div>
            </div>
          ) : (
            <div className={s.resultPlaceholder}>
              <p className={s.resultLabel}>Preview</p>
              <p className={s.placeholderToken}>
                <span className={s.tokenHostMuted}>{prefix}</span>
                <span className={s.tokenCodeMuted}>{normalizeAlias(alias) || "your-code"}</span>
              </p>
              <p className={s.placeholderText}>
                Your new link appears here, ready to copy. Find all your links in{" "}
                <RouterLink to="/links">My links</RouterLink>.
              </p>
            </div>
          )}
        </aside>
      </div>
    </>
  );
}
