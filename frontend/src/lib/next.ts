/**
 * Where to go after signing in (bugs.md #24). Pages that find the session expired send
 * the user to /login?next=<where they were>; only same-site paths are followed, so the
 * parameter can't be used to send someone to another site after they sign in.
 */
export function loginPath(): string {
  if (typeof window === "undefined") return "/login";
  const here = window.location.pathname + window.location.search;
  // Nothing worth returning to from the sign-in page itself or the landing page
  if (here === "/" || here.startsWith("/login")) return "/login";
  return `/login?next=${encodeURIComponent(here)}`;
}

export function safeNext(raw: string | null | undefined, fallback = "/dashboard"): string {
  if (!raw) return fallback;
  // A path on this site: one leading slash, not "//host" or "/\host" (both leave the site)
  if (!/^\/(?![/\\])/.test(raw)) return fallback;
  return raw;
}
