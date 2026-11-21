import { useEffect, useState } from "react";
import { splitShortUrl } from "../../shared/format";
import { linksApi, type Link } from "./api";

// The backend has no "config" endpoint; the public short-link host (PUBLIC_HOST) is
// only visible inside each link's short_url. Remember it once we've seen one.
let known: string | null = null;

export function rememberHost(link: Link | null | undefined): void {
  if (link) known = splitShortUrl(link.short_url, link.code).prefix;
}

/** "localhost:18080/" for the alias input prefix. Before any link exists it falls back
 *  to this page's host (correct behind Nginx, where app and short links share a host),
 *  or in `vite` dev to LINKFORGE_PUBLIC_HOST (see vite.config.ts). */
export function publicHostPrefix(latest?: Link | null): string {
  rememberHost(latest);
  const fallback = import.meta.env.DEV && __DEV_PUBLIC_HOST__ ? __DEV_PUBLIC_HOST__ : window.location.host;
  return known ?? `${fallback}/`;
}

/** Ensure the host is known by peeking at the newest link (one tiny request, once). */
export function usePublicHost(): string {
  const [prefix, setPrefix] = useState(publicHostPrefix());
  useEffect(() => {
    if (known) return;
    const ctrl = new AbortController();
    linksApi
      .list({ limit: 1 }, ctrl.signal)
      .then((p) => {
        rememberHost(p.items[0]);
        setPrefix(publicHostPrefix());
      })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, []);
  return prefix;
}
