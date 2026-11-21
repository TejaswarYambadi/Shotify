import { useEffect, useState } from "react";
import { ApiError, isAbort } from "../../shared/api/client";
import { ALIAS_RULE, checkAliasShape, normalizeAlias } from "../../shared/format";
import { linksApi } from "./api";

export type AliasStatus =
  | { kind: "idle" }
  | { kind: "checking" }
  | { kind: "available" }
  | { kind: "unavailable"; message: string }
  | { kind: "unknown"; message: string };

const REASON_TEXT = {
  taken: "That alias is already taken.",
  reserved: "This alias is reserved.",
  invalid_format: `Aliases are ${ALIAS_RULE}`,
} as const;

/** Debounced live availability check (GET /aliases/{alias}/availability).
 *  Shape is checked locally first so obviously invalid input never hits the API. */
export function useAliasCheck(raw: string, delayMs = 400): AliasStatus {
  const [status, setStatus] = useState<AliasStatus>({ kind: "idle" });

  useEffect(() => {
    const shape = checkAliasShape(raw);
    if (shape === "empty") {
      setStatus({ kind: "idle" });
      return;
    }
    if (shape !== "ok") {
      setStatus({ kind: "unavailable", message: REASON_TEXT[shape] });
      return;
    }
    setStatus({ kind: "checking" });
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const res = await linksApi.aliasAvailability(normalizeAlias(raw), ctrl.signal);
        setStatus(
          res.available
            ? { kind: "available" }
            : { kind: "unavailable", message: REASON_TEXT[res.reason ?? "taken"] },
        );
      } catch (e) {
        if (isAbort(e)) return;
        // Rate limited or offline: don't block the form; the server decides on create.
        const msg =
          e instanceof ApiError && e.status === 429
            ? "Live check paused for a moment. We'll check the alias when you create the link."
            : "Couldn't check availability. We'll check when you create the link.";
        setStatus({ kind: "unknown", message: msg });
      }
    }, delayMs);
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [raw, delayMs]);

  return status;
}
