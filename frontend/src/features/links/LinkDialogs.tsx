// Edit (destination + title) and delete-confirm dialogs, shared by My links and Link details.
import { useEffect, useState, type FormEvent } from "react";
import { ApiError, errorMessage } from "../../shared/api/client";
import { Button } from "../../shared/ui/Button";
import { Field } from "../../shared/ui/Field";
import { Notice } from "../../shared/ui/Feedback";
import { Dialog, DialogActions } from "../../shared/ui/Overlay";
import { linksApi, type Link, type UpdateLinkInput } from "./api";
import { validateDestination } from "./CreateLinkPage";
import { focusFirstError } from "../../shared/ui/focus";

export function EditLinkDialog({
  link,
  onClose,
  onSaved,
}: {
  link: Link | null;
  onClose: () => void;
  onSaved: (updated: Link) => void;
}) {
  const [destination, setDestination] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});

  useEffect(() => {
    if (link) {
      setDestination(link.destination_url);
      setTitle(link.title ?? "");
      setError(null);
      setFields({});
    }
  }, [link]);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    if (!link) return;
    const destErr = validateDestination(destination);
    if (destErr) {
      setFields({ destination_url: destErr });
      focusFirstError(form);
      return;
    }
    // Send only what changed: a destination change creates a new version.
    const body: UpdateLinkInput = {};
    if (destination.trim() !== link.destination_url) body.destination_url = destination.trim();
    if ((title.trim() || null) !== link.title) body.title = title.trim() || null;
    if (Object.keys(body).length === 0) {
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    setFields({});
    try {
      onSaved(await linksApi.update(link.id, body));
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        setFields(err.fields());
        focusFirstError(form);
      }
      if (err instanceof ApiError && err.code === "link_disabled") {
        setError("An operator disabled this link, so it can't be edited.");
      } else if (!(err instanceof ApiError && err.status === 422 && err.fieldErrors.length)) {
        setError(errorMessage(err));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={link !== null}
      onClose={onClose}
      title="Edit link"
      description="The short link stays the same. Changing the destination is saved as a new version, and earlier clicks keep their analytics."
    >
      <form onSubmit={submit} noValidate style={{ display: "grid", gap: "var(--space-4)" }}>
        {error && <Notice tone="error">{error}</Notice>}
        <Field
          label="Destination URL"
          type="url"
          inputMode="url"
          mono
          spellCheck={false}
          value={destination}
          onChange={(e) => setDestination(e.target.value)}
          error={fields.destination_url}
          maxLength={2048}
          autoFocus
        />
        <Field
          label="Title"
          optional
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          error={fields.title}
          maxLength={200}
        />
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={busy}>
            Save changes
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

export function DeleteLinkDialog({
  link,
  onClose,
  onDeleted,
}: {
  link: Link | null;
  onClose: () => void;
  onDeleted: (link: Link) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setError(null), [link]);

  return (
    <Dialog
      open={link !== null}
      onClose={onClose}
      title="Delete this link?"
      description="It stops redirecting right away. You can restore it from Deleted links for 30 days; after that it's removed for good and the code is never reused."
    >
      {error && <Notice tone="error">{error}</Notice>}
      {link && (
        <p className="mono" style={{ overflowWrap: "anywhere", color: "var(--slate)", fontSize: "var(--text-sm)" }}>
          {link.short_url}
        </p>
      )}
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="danger"
          loading={busy}
          onClick={async () => {
            if (!link) return;
            setBusy(true);
            setError(null);
            try {
              await linksApi.remove(link.id);
              onDeleted(link);
            } catch (err) {
              setError(errorMessage(err));
            } finally {
              setBusy(false);
            }
          }}
        >
          Delete link
        </Button>
      </DialogActions>
    </Dialog>
  );
}

/** Restore; 404 means the 30-day window has passed (or it's gone). */
export async function restoreLink(link: Link): Promise<{ ok: true; link: Link } | { ok: false; message: string }> {
  try {
    return { ok: true, link: await linksApi.restore(link.id) };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return { ok: false, message: "This link can no longer be restored: the 30-day window has passed." };
    }
    return { ok: false, message: errorMessage(err) };
  }
}
