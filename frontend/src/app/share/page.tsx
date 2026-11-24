"use client";

import { useEffect, useRef, useState } from "react";
import { SoloShell } from "@/components/Brand";
import Turnstile, { useTurnstile } from "@/components/Turnstile";
import { apiRaw, fileNameFrom, formatBytes, post, saveBlob } from "@/lib/api";

type Claim = { title: string; gallery: boolean; items: number; proof: boolean; code_sent_to: string; downloads_per_file: number };
type Item = { package_id: string; file_name: string; file_size_bytes: number; downloads_left: number; is_image: boolean };
type Session = { token: string; download_token: string };

// Link format: /share#<token>. The fragment never reaches any server or log.
export default function SharePage() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [claim, setClaim] = useState<Claim | null>(null);
  const [downloadToken, setDownloadToken] = useState<string | null>(null);
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<string | null>(null);
  const turnstile = useTurnstile("share_claim");

  const tokenRead = useRef(false);
  useEffect(() => {
    // Read once: React Strict Mode (next dev) runs effects twice, and the second run
    // would see the hash already cleared below and report the link as incomplete
    if (tokenRead.current) return;
    tokenRead.current = true;
    let t = window.location.hash.slice(1) || null;
    if (!t) {
      const sp = new URLSearchParams(window.location.search);
      t = sp.get("token") || sp.get("t") || null;
    }
    if (!t) {
      const path = decodeURIComponent(window.location.pathname);
      const hashIdx = path.indexOf("#");
      if (hashIdx !== -1) {
        t = path.slice(hashIdx + 1) || null;
      }
    }
    setToken(t);
    // Drop the token from the address bar so it isn't left in browser history
    history.replaceState(null, "", "/share/");
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const requestCode = () =>
    run(async () => {
      setClaim(await turnstile.withToken((options) => post<Claim>("/shares/claim", { token }, options)));
    });

  function verify(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const code = new FormData(e.currentTarget).get("code");
    run(async () => {
      const r = await post<{ download_token: string }>("/shares/claim/verify", { token, code });
      setDownloadToken(r.download_token);
      setItems((await post<{ items: Item[] }>("/shares/items", { token, download_token: r.download_token })).items);
    });
  }

  async function fetchItem(item: Item) {
    const res = await apiRaw("/shares/download", {
      method: "POST",
      body: JSON.stringify({ token, download_token: downloadToken, package_id: item.package_id }),
    });
    saveBlob(await res.blob(), fileNameFrom(res, item.file_name));
    setItems((list) => list?.map((i) => (i.package_id === item.package_id ? { ...i, downloads_left: i.downloads_left - 1 } : i)) ?? null);
  }

  const downloadOne = (item: Item) => run(() => fetchItem(item));

  const downloadAll = () =>
    run(async () => {
      const todo = (items ?? []).filter((i) => i.downloads_left > 0);
      for (const [n, item] of todo.entries()) {
        setProgress(`Preparing ${n + 1} of ${todo.length}…`);
        await fetchItem(item);
      }
      setProgress(null);
    });

  const session: Session | null = token && downloadToken ? { token, download_token: downloadToken } : null;
  const inGallery = !!(items && claim?.gallery);

  let body: React.ReactNode;
  if (token === undefined) {
    body = null;
  } else if (token === null) {
    body = (
      <div className="callout alert">
        <p className="err">This link is incomplete. Ask the sender to send it again.</p>
      </div>
    );
  } else if (!claim) {
    body = (
      <div className="stack">
        <p className="muted">
          Someone has sent you protected files. To confirm it&apos;s you, we&apos;ll email a one-time code
          to the address they were sent to.
        </p>
        <Turnstile {...turnstile.widgetProps} />
        <button className="btn block" onClick={requestCode} disabled={busy || !turnstile.canSubmit}>
          {busy ? "Checking link…" : turnstile.label("Email me a code")}
        </button>
      </div>
    );
  } else if (!items) {
    body = (
      <form className="stack" method="post" action="#" onSubmit={verify}>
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
            maxLength={6}
            autoComplete="one-time-code"
          />
        </label>
        <button className="btn block" disabled={busy}>{busy ? "Verifying…" : "Verify"}</button>
        <Turnstile {...turnstile.widgetProps} />
        <button
          type="button"
          className="btn secondary block"
          onClick={requestCode}
          disabled={busy || !turnstile.canSubmit}
        >
          {turnstile.label("Send a new code")}
        </button>
      </form>
    );
  } else {
    body = (
      <div className="stack">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <p>
            <b>{claim.title}</b> <span className="muted">· {items.length} file{items.length === 1 ? "" : "s"}</span>
          </p>
          {items.length > 1 && (
            <button
              className="btn small"
              onClick={downloadAll}
              disabled={busy || items.every((i) => i.downloads_left <= 0)}
            >
              {progress ?? "Download all"}
            </button>
          )}
        </div>
        <p className="small muted">
          {claim.proof
            ? "These are preview proofs (reduced size, visibly marked). The sender can release the full originals later."
            : "Every copy is uniquely watermarked to you."}{" "}
          Each file can be downloaded {claim.downloads_per_file} time{claim.downloads_per_file === 1 ? "" : "s"}.
        </p>
        <ul className={inGallery ? "gallery-grid" : "file-list"}>
          {items.map((item) =>
            inGallery ? (
              <li key={item.package_id} className="gallery-card">
                <Preview session={session!} item={item} />
                <div className="gallery-meta">
                  <span className="file-name" title={item.file_name}>
                    <span className="name-text">{item.file_name}</span>
                  </span>
                  <button
                    className="btn secondary small"
                    onClick={() => downloadOne(item)}
                    disabled={busy || item.downloads_left <= 0}
                  >
                    {item.downloads_left <= 0 ? "Limit reached" : "Download"}
                  </button>
                </div>
              </li>
            ) : (
              <li key={item.package_id} className="stack-sm" style={{ padding: "12px 0", borderBottom: "1px solid var(--color-border)" }}>
                <span className="small muted">
                  {item.file_name} · {formatBytes(item.file_size_bytes)} · {item.downloads_left} download{item.downloads_left === 1 ? "" : "s"} left
                </span>
                <button
                  className="btn block"
                  onClick={() => downloadOne(item)}
                  disabled={busy || item.downloads_left <= 0}
                >
                  {busy ? "Decrypting…" : item.downloads_left <= 0 ? "Limit reached" : "Download"}
                </button>
              </li>
            ),
          )}
        </ul>
      </div>
    );
  }

  return (
    <SoloShell
      wide={inGallery}
      right={<span className="label">{claim?.code_sent_to ?? (inGallery ? "Protected gallery" : "Secure transfer")}</span>}
    >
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
        {body}
        {error && <p className="error">{error}</p>}
      </div>

      {!inGallery && (
        <p className="small muted">
          Your copies carry an invisible watermark tied to this delivery, with download limits and expiry set by the sender.
        </p>
      )}
    </SoloShell>
  );
}

/** Watermarked thumbnail, fetched with the session (POST, so no token in any URL). */
function Preview({ session, item }: { session: Session; item: Item }) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!item.is_image) return;
    let url: string | null = null;
    let cancelled = false;
    apiRaw("/shares/preview", { method: "POST", body: JSON.stringify({ ...session, package_id: item.package_id }) })
      .then((r) => r.blob())
      .then((b) => {
        if (cancelled) return;
        url = URL.createObjectURL(b);
        setSrc(url);
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [session.token, session.download_token, item.package_id, item.is_image]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="gallery-thumb">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {src ? <img src={src} alt={item.file_name} /> : <span className="ext">{failed || !item.is_image ? item.file_name.split(".").pop()?.toUpperCase() : "…"}</span>}
    </div>
  );
}
