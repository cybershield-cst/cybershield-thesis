// The API's Turnstile refusals (security/turnstile.py), except "not configured", a
// deployment problem that should be reported as it is
const PROXY_ERRORS = new Set([502, 503]);
const BOT_CHECK = /bot verification (token|failed)|could not verify bot challenge/i;
const BOT_CHECK_MESSAGE =
  "We couldn't confirm you're not a bot. Wait for the check above to finish, or press " +
  "\"Try the check again\". A VPN, private DNS or ad blocker can make it fail.";

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "/api";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** The API's `detail`, a string or FastAPI's list of validation errors; null if none. */
async function readDetail(res: Response): Promise<string | null> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d: { msg: string }) => d.msg).join("; ");
  } catch {
    /* not JSON */
  }
  return null;
}

async function errorMessage(res: Response): Promise<string> {
  const devDetail = await readDetail(res);

  if (res.status === 504) {
    return "The request timed out. Please try again shortly.";
  }

  if (devDetail && BOT_CHECK.test(devDetail)) return BOT_CHECK_MESSAGE;

  // A 502 or 503 from the proxy has no JSON body: the API is down or restarting. One
  // from the API itself explains what failed (email not sent, processing busy, …).
  if (PROXY_ERRORS.has(res.status) && !devDetail) {
    return "The service is unavailable right now. Please try again shortly.";
  }

  const message = devDetail ?? `${res.status} ${res.statusText}`;
  return res.status === 429 ? withRetryAfter(message, res.headers.get("Retry-After")) : message;
}

/** "… Try again in 15 minutes." from Retry-After, unless the message already says when. */
function withRetryAfter(message: string, header: string | null): string {
  const seconds = Number(header);
  // Under 5 s (or missing) isn't worth mentioning
  if (!(seconds >= 5)) return message;
  if (/try again in/i.test(message)) return message;
  const minutes = Math.ceil(seconds / 60);
  const wait = seconds < 60 ? `${seconds} seconds` : `${minutes} minute${minutes === 1 ? "" : "s"}`;
  return `${message.replace(/\.?$/, ".")} Try again in ${wait}.`;
}

/** Fetch against the API with the session cookie. Returns the raw Response. */
export async function apiRaw(path: string, init: RequestInit = {}): Promise<Response> {
  const isForm = init.body instanceof FormData;
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: isForm ? init.headers : { "Content-Type": "application/json", ...init.headers },
  });
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  return res;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiRaw(path, init);
  return res.status === 204 ? (undefined as T) : res.json();
}

export const post = <T,>(path: string, body?: unknown, init?: RequestInit) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body), ...init });

/** Fired on window after the signed-in user's display name changes, so the sidebar can update. */
export const ACCOUNT_UPDATED_EVENT = "cst:account-updated";

export function announceDisplayName(displayName: string | null) {
  window.dispatchEvent(new CustomEvent<{ display_name: string | null }>(ACCOUNT_UPDATED_EVENT, { detail: { display_name: displayName } }));
}

export function saveBlob(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: fileName });
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Not straight away: Safari and Firefox can cancel (or save an empty file for) a
  // download whose blob URL is revoked before the download has started
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function fileNameFrom(res: Response, fallback: string): string {
  const m = res.headers.get("Content-Disposition")?.match(/filename\*=UTF-8''([^;]+)/);
  return m ? decodeURIComponent(m[1]) : fallback;
}

export function formatBytes(n: number): string {
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
}
