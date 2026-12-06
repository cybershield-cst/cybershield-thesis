"use client";

import { useEffect, useRef, useState } from "react";
import { SoloShell } from "@/components/Brand";
import Turnstile, { useTurnstile } from "@/components/Turnstile";
import { ApiError, apiRaw, fileNameFrom, formatBytes, post, saveBlob } from "@/lib/api";

type Claim = { title: string; gallery: boolean; items: number; proof: boolean; code_sent_to: string; downloads_per_file: number };
type Item = {
  package_id: string;
  /** Downloaded in this session: a repeat is free for a while (bugs.md #2), so allow it */
  downloaded?: boolean;
  file_name: string;
  file_size_bytes: number;
  downloads_left: number;
  is_image: boolean;
  watermarked?: boolean; // older APIs omit it: assume watermarked, as before
};
type ItemsResponse = { items: Item[]; proof?: boolean };
type Session = { token: string; download_token: string };
type TurnstileHandle = ReturnType<typeof useTurnstile>;

// Tokens are URL-safe base64. Mail apps and copy-paste often carry along punctuation
// around a link ("…/share/#abc)." or "<…>"), which would make a valid link look invalid.
const cleanToken = (raw: string | null): string | null =>
  raw ? raw.trim().replace(/^[^A-Za-z0-9_-]+|[^A-Za-z0-9_-]+$/g, "") || null : null;

function readShareTokenFromLocation(): string | null {
  const hashToken = window.location.hash.slice(1);
  if (hashToken) return cleanToken(hashToken);
  const sp = new URLSearchParams(window.location.search);
  const queryToken = sp.get("token") || sp.get("t");
  if (queryToken) return cleanToken(queryToken);
  const path = decodeURIComponent(window.location.pathname);
  const hashIdx = path.indexOf("#");
  return hashIdx !== -1 ? cleanToken(path.slice(hashIdx + 1)) : null;
}

// The token is removed from the address bar, so a reload (pull to refresh, or a phone
// reloading the tab after the user switched to their mail app for the code) would lose
// it. sessionStorage keeps it for this tab only, and is cleared when the tab closes.
const TOKEN_KEY = "cst:share-token";

function rememberToken(token: string | null): string | null {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    /* storage disabled (private mode in some browsers): fall back to memory only */
  }
  return token;
}

function MissingTokenNotice() {
  return (
    <div className="callout alert">
      <p className="err">This link is incomplete. Ask the sender to send it again.</p>
    </div>
  );
}

function ClaimCodeStep({
  busy,
  turnstile,
  onRequestCode,
}: {
  busy: boolean;
  turnstile: TurnstileHandle;
  onRequestCode: () => void;
}) {
  return (
    <div className="stack">
      <p className="muted">
        Someone has sent you protected files. To confirm it&apos;s you, we&apos;ll email a one-time code
        to the address they were sent to.
      </p>
      <Turnstile {...turnstile.widgetProps} />
      <button className="btn block" onClick={onRequestCode} disabled={busy || !turnstile.canSubmit}>
        {busy ? "Checking link…" : turnstile.label("Email me a code")}
      </button>
    </div>
  );
}

function VerifyOtpStep({
  claim,
  busy,
  turnstile,
  code,
  onCodeChange,
  onVerify,
  onRequestCode,
}: {
  claim: Claim;
  busy: boolean;
  turnstile: TurnstileHandle;
  code: string;
  onCodeChange: (code: string) => void;
  onVerify: (e: React.FormEvent<HTMLFormElement>) => void;
  onRequestCode: () => void;
}) {
  return (
    <form className="stack" method="post" action="#" onSubmit={onVerify}>
      <p>
        <b>{claim.title}</b>
        {claim.gallery && <span className="muted"> · {claim.items} files</span>}
      </p>
      <label className="field">
        <span>Code sent to {claim.code_sent_to}</span>
        <input
          name="code"
          className="input code"
          required
          autoFocus
          inputMode="numeric"
          pattern="\d{6}"
          autoComplete="one-time-code"
          // No maxLength: it would cut a pasted "123 456" to "123 45" before the spaces are removed
          value={code}
          onChange={(e) => onCodeChange(e.target.value.replace(/\D/g, "").slice(0, 6))}
        />
      </label>
      <button className="btn block" disabled={busy}>{busy ? "Verifying…" : "Verify"}</button>
      <Turnstile {...turnstile.widgetProps} />
      <button
        type="button"
        className="btn secondary block"
        onClick={onRequestCode}
        disabled={busy || !turnstile.canSubmit}
      >
        {turnstile.label("Send a new code")}
      </button>
    </form>
  );
}

function LoadItemsRetry({ busy, onRetry }: { busy: boolean; onRetry: () => void }) {
  return (
    <div className="stack">
      <p className="muted">Your code was accepted, but the list of files didn&apos;t load.</p>
      <button type="button" className="btn block" onClick={onRetry} disabled={busy}>
        {busy ? "Loading…" : "Try again"}
      </button>
    </div>
  );
}

const canDownload = (item: Item) => item.downloads_left > 0 || Boolean(item.downloaded);

function downloadLabel(item: Item): string {
  if (item.downloaded) return "Download again";
  return item.downloads_left > 0 ? "Download" : "Limit reached";
}

function GalleryItemCard({
  session,
  item,
  busy,
  onDownload,
}: {
  session: Session;
  item: Item;
  busy: boolean;
  onDownload: (item: Item) => void;
}) {
  return (
    <li className="gallery-card">
      <Preview session={session} item={item} />
      <div className="gallery-meta">
        <span className="file-name" title={item.file_name}>
          <span className="name-text">{item.file_name}</span>
        </span>
        <button
          className="btn secondary small"
          onClick={() => onDownload(item)}
          disabled={busy || !canDownload(item)}
        >
          {downloadLabel(item)}
        </button>
      </div>
    </li>
  );
}

function SingleFileItemRow({
  item,
  busy,
  onDownload,
}: {
  item: Item;
  busy: boolean;
  onDownload: (item: Item) => void;
}) {
  const label = busy ? "Decrypting…" : downloadLabel(item);
  const countWord = item.downloads_left === 1 ? "download" : "downloads";
  return (
    <li className="stack-sm" style={{ padding: "12px 0", borderBottom: "1px solid var(--color-border)" }}>
      <span className="small muted">
        {item.file_name} · {formatBytes(item.file_size_bytes)} · {item.downloads_left} {countWord} left
      </span>
      <button className="btn block" onClick={() => onDownload(item)} disabled={busy || !canDownload(item)}>
        {label}
      </button>
    </li>
  );
}

/** What the recipient's copies carry: only promise a watermark where there will be one. */
function deliveryNote(proof: boolean, items: Item[]): string {
  if (proof) return "These are preview proofs (reduced size, visibly marked). The sender can release the full originals later.";
  const marked = items.filter((i) => i.watermarked !== false).length;
  if (marked === items.length) return "Every copy is uniquely watermarked to you.";
  if (marked === 0) return "These files are delivered exactly as the sender uploaded them.";
  return "Images are uniquely watermarked to you; other files are delivered as uploaded.";
}

function DownloadsStep({
  claim,
  items,
  session,
  inGallery,
  busy,
  progress,
  onDownloadOne,
  onDownloadAll,
}: {
  claim: Claim;
  items: Item[];
  session: Session;
  inGallery: boolean;
  busy: boolean;
  progress: string | null;
  onDownloadOne: (item: Item) => void;
  onDownloadAll: () => void;
}) {
  const fileWord = items.length === 1 ? "file" : "files";
  const perFileWord = claim.downloads_per_file === 1 ? "time" : "times";
  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <p>
          <b>{claim.title}</b> <span className="muted">· {items.length} {fileWord}</span>
        </p>
        {items.length > 1 && (
          <button
            className="btn small"
            onClick={onDownloadAll}
            disabled={busy || !items.some(canDownload)}
          >
            {progress ?? "Download all"}
          </button>
        )}
      </div>
      <p className="small muted">
        {deliveryNote(claim.proof, items)}{" "}
        Each file can be downloaded {claim.downloads_per_file} {perFileWord}. If a download breaks, you can
        try it again a few times within 15 minutes without using another one.
        {items.length > 1 && " Your browser may ask to allow several downloads at once."}
      </p>
      <ul className={inGallery ? "gallery-grid" : "file-list"}>
        {items.map((item) =>
          inGallery ? (
            <GalleryItemCard key={item.package_id} session={session} item={item} busy={busy} onDownload={onDownloadOne} />
          ) : (
            <SingleFileItemRow key={item.package_id} item={item} busy={busy} onDownload={onDownloadOne} />
          ),
        )}
      </ul>
    </div>
  );
}

function ShareStepBody({
  token,
  claim,
  items,
  session,
  inGallery,
  busy,
  progress,
  turnstile,
  code,
  onCodeChange,
  onRequestCode,
  onVerify,
  onLoadItems,
  onDownloadOne,
  onDownloadAll,
}: {
  token: string | null | undefined;
  claim: Claim | null;
  items: Item[] | null;
  session: Session | null;
  inGallery: boolean;
  busy: boolean;
  progress: string | null;
  turnstile: TurnstileHandle;
  code: string;
  onCodeChange: (code: string) => void;
  onRequestCode: () => void;
  onVerify: (e: React.FormEvent<HTMLFormElement>) => void;
  onLoadItems: () => void;
  onDownloadOne: (item: Item) => void;
  onDownloadAll: () => void;
}) {
  if (token === undefined) return null;
  if (token === null) return <MissingTokenNotice />;
  if (!claim) return <ClaimCodeStep busy={busy} turnstile={turnstile} onRequestCode={onRequestCode} />;
  // Verified, but the file list failed to load: the code is used up, so retry the list
  if (session && !items) return <LoadItemsRetry busy={busy} onRetry={onLoadItems} />;
  if (!items || !session) {
    return (
      <VerifyOtpStep
        claim={claim}
        busy={busy}
        turnstile={turnstile}
        code={code}
        onCodeChange={onCodeChange}
        onVerify={onVerify}
        onRequestCode={onRequestCode}
      />
    );
  }
  return (
    <DownloadsStep
      claim={claim}
      items={items}
      session={session}
      inGallery={inGallery}
      busy={busy}
      progress={progress}
      onDownloadOne={onDownloadOne}
      onDownloadAll={onDownloadAll}
    />
  );
}

const SESSION_EXPIRED = "Your download session has expired. Request a new code to continue.";

// 401 after verifying: the 15-minute download token expired (the link itself answers 410)
const isSessionExpired = (err: unknown) => err instanceof ApiError && err.status === 401;

// 422 on the first request: the token isn't even the right shape (cut short in an email)
const INCOMPLETE = "This link is incomplete. Open it again from the email, or ask the sender for a new link.";
const isMalformedLink = (err: unknown) => err instanceof ApiError && err.status === 422;

// Link format: /share#<token>. The fragment never reaches any server or log.
export default function SharePage() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [claim, setClaim] = useState<Claim | null>(null);
  const [downloadToken, setDownloadToken] = useState<string | null>(null);
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const turnstile = useTurnstile("share_claim");

  const tokenRead = useRef(false);
  useEffect(() => {
    // Read once: React Strict Mode (next dev) runs effects twice, and the second run
    // would see the hash already cleared below and report the link as incomplete
    if (tokenRead.current) return;
    tokenRead.current = true;
    setToken(rememberToken(readShareTokenFromLocation()));
    // Drop the token from the address bar so it isn't left in browser history
    history.replaceState(null, "", "/share/");
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      if (downloadToken && isSessionExpired(err)) {
        // Back to the code step: the link token is still in memory, so a new code works
        setDownloadToken(null);
        setItems(null);
        setProgress(null);
        setError(SESSION_EXPIRED);
      } else if (!claim && isMalformedLink(err)) {
        setError(INCOMPLETE);
      } else {
        setError((err as Error).message);
      }
    } finally {
      setBusy(false);
    }
  }

  const requestCode = () =>
    run(async () => {
      setClaim(await turnstile.withToken((options) => post<Claim>("/shares/claim", { token }, options)));
      // A new code replaces the old one: clear what was typed so it isn't submitted by mistake
      setCode("");
    });

  async function loadItems(dt: string) {
    const res = await post<ItemsResponse>("/shares/items", { token, download_token: dt });
    // The share's mode can change after the claim (originals released): trust the fresh value
    if (typeof res.proof === "boolean") {
      const proof = res.proof;
      setClaim((c) => (c ? { ...c, proof } : c));
    }
    setItems(res.items);
  }

  function verify(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    run(async () => {
      const r = await post<{ download_token: string }>("/shares/claim/verify", { token, code });
      setDownloadToken(r.download_token);
      setCode("");
      await loadItems(r.download_token);
    });
  }

  const retryItems = () => run(() => (downloadToken ? loadItems(downloadToken) : Promise.resolve()));

  async function fetchItem(item: Item) {
    const res = await apiRaw("/shares/download", {
      method: "POST",
      body: JSON.stringify({ token, download_token: downloadToken, package_id: item.package_id }),
    });
    saveBlob(await res.blob(), fileNameFrom(res, item.file_name));
    // A free repeat (X-CST-Download-Counted: 0) leaves the count as it was
    const counted = res.headers.get("X-CST-Download-Counted") !== "0";
    setItems(
      (list) =>
        list?.map((i) =>
          i.package_id === item.package_id
            ? { ...i, downloaded: true, downloads_left: counted ? Math.max(i.downloads_left - 1, 0) : i.downloads_left }
            : i,
        ) ?? null,
    );
  }

  const downloadOne = (item: Item) => run(() => fetchItem(item));

  const downloadAll = () =>
    run(async () => {
      const todo = (items ?? []).filter((i) => i.downloads_left > 0 && !i.downloaded);
      const failed: string[] = [];
      try {
        for (const [n, item] of todo.entries()) {
          setProgress(`Preparing ${n + 1} of ${todo.length}…`);
          try {
            await fetchItem(item);
          } catch (err) {
            if (isSessionExpired(err)) throw err; // every later file would fail the same way
            failed.push(item.file_name);
          }
        }
      } finally {
        setProgress(null);
      }
      if (failed.length) {
        throw new Error(`Couldn't download ${failed.length} of ${todo.length} files (${failed.join(", ")}). Try them again individually.`);
      }
    });

  const session: Session | null = token && downloadToken ? { token, download_token: downloadToken } : null;
  const inGallery = Boolean(items && claim?.gallery);
  const contextLabel = inGallery ? "Protected gallery" : "Secure transfer";

  return (
    <SoloShell wide={inGallery} right={<span className="label">{claim?.code_sent_to ?? contextLabel}</span>}>
      <div className="stack-sm">
        <span className="label eyebrow">{claim?.gallery ? "Protected gallery" : "Protected file"}</span>
        <h1 className="h1">Secure download</h1>
        {!inGallery && (
          <p className="lead">
            Files shared with you through CyberShield. A one-time code sent to your email confirms it&apos;s you; no account needed.
          </p>
        )}
      </div>

      <div className="card stack">
        <ShareStepBody
          token={token}
          claim={claim}
          items={items}
          session={session}
          inGallery={inGallery}
          busy={busy}
          progress={progress}
          turnstile={turnstile}
          code={code}
          onCodeChange={setCode}
          onRequestCode={requestCode}
          onVerify={verify}
          onLoadItems={retryItems}
          onDownloadOne={downloadOne}
          onDownloadAll={downloadAll}
        />
        {error && <p className="error">{error}</p>}
      </div>

      {!inGallery && (
        <p className="small muted">
          Download limits and expiry are set by the sender. Watermarked copies carry an invisible mark tied to this delivery.
        </p>
      )}
    </SoloShell>
  );
}

// A gallery can hold up to 1000 files, and every preview is rendered on the server:
// load them only as they scroll into view, a few at a time.
const MAX_PREVIEW_REQUESTS = 4;
let previewsInFlight = 0;
const previewQueue: (() => void)[] = [];

function throttled<T>(task: () => Promise<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const start = () => {
      previewsInFlight++;
      task().then(resolve, reject).finally(() => {
        previewsInFlight--;
        previewQueue.shift()?.();
      });
    };
    if (previewsInFlight < MAX_PREVIEW_REQUESTS) start();
    else previewQueue.push(start);
  });
}

function fetchPreview(session: Session, packageId: string) {
  return apiRaw("/shares/preview", {
    method: "POST",
    body: JSON.stringify({ ...session, package_id: packageId }),
  })
    .then((r) => r.blob())
    .then((b) => URL.createObjectURL(b));
}

/** One retry: a single slow or dropped request shouldn't leave a blank tile for good. */
const loadPreviewBlobUrl = (session: Session, packageId: string) =>
  throttled(() => fetchPreview(session, packageId).catch(() => fetchPreview(session, packageId)));

/** True once `ref` has come near the viewport (at once where IntersectionObserver is missing). */
function useNearViewport(ref: React.RefObject<Element | null>) {
  const [near, setNear] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (near || !ref.current) return;
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) setNear(true);
    }, { rootMargin: "200px" });
    io.observe(ref.current);
    return () => io.disconnect();
  }, [near, ref]);
  return near;
}

function usePreviewSrc(session: Session, item: Item, visible: boolean) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!item.is_image || !visible) return;
    let url: string | null = null;
    let cancelled = false;
    loadPreviewBlobUrl(session, item.package_id)
      .then((nextUrl) => {
        if (cancelled) {
          URL.revokeObjectURL(nextUrl);
          return;
        }
        url = nextUrl;
        setSrc(nextUrl);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [session.token, session.download_token, item.package_id, item.is_image, visible]); // eslint-disable-line react-hooks/exhaustive-deps

  return { src, failed };
}

/** Watermarked thumbnail, fetched with the session (POST, so no token in any URL). */
function Preview({ session, item }: { session: Session; item: Item }) {
  const ref = useRef<HTMLDivElement>(null);
  const visible = useNearViewport(ref);
  const { src, failed } = usePreviewSrc(session, item, visible);
  const ext = item.file_name.split(".").pop()?.toUpperCase();
  const placeholder = failed || !item.is_image ? ext : "…";
  return (
    <div className="gallery-thumb" ref={ref}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {src ? <img src={src} alt={item.file_name} /> : <span className="ext">{placeholder}</span>}
    </div>
  );
}
