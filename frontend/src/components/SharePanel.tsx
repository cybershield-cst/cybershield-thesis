"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, post } from "@/lib/api";
import { useEmailVerified } from "@/lib/emailVerification";

type Share = {
  share_id: string;
  recipient_email: string;
  title: string | null;
  status: string;
  max_downloads: number;
  expires_at: string;
  mode: "original" | "proof";
  proof_px: number;
  gallery: boolean;
  items: number;
  downloads: number;
};

/** What is being shared: one file, or a whole folder (gallery, incl. subfolders). */
export type ShareTarget =
  | { kind: "file"; id: string; name?: string; isImage: boolean; watermarkEnabled?: boolean }
  | { kind: "folder"; id: string; name?: string };

const fmtDate = (s: string) => new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

const VERIFY_HINT = "Verify your email address to have links emailed for you. You can still create a link and send it yourself.";

type Issued = { link: string; to: string; emailed: boolean; blocked?: string };

/** The API's 403 for an emailed share from an unverified account. */
const isVerifyEmailRefusal = (err: unknown): err is ApiError =>
  err instanceof ApiError && err.status === 403 && /verify your email/i.test(err.message);

export default function SharePanel({
  target,
  title,
  onClose,
  onToggleWatermark,
  onChanged,
  onError,
}: {
  target: ShareTarget;
  title?: string;
  onClose?: () => void;
  onToggleWatermark?: () => void | Promise<void>;
  onChanged: () => void;
  onError: (e: unknown) => void;
}) {
  const [shares, setShares] = useState<Share[]>([]);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // Unverified accounts can't have links emailed (the API refuses with 403); null = unknown
  const emailVerified = useEmailVerified();
  const canEmail = emailVerified !== false;
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [wmBusy, setWmBusy] = useState(false);
  const [mode, setMode] = useState<"proof" | "original">("proof");

  const gallery = target.kind === "folder";
  const wmEnabled = target.kind === "file" ? (target.watermarkEnabled ?? true) : true;
  // Folders may hold images: offer proofs (non-images and unwatermarked images are delivered as originals)
  const canProof = gallery || (target.isImage && wmEnabled);
  const query = gallery ? `folder_id=${target.id}` : `package_id=${target.id}`;
  const displayName = title ?? target.name;
  const heading = gallery
    ? displayName
      ? `Share “${displayName}” as a gallery`
      : "Share folder as a gallery"
    : displayName
      ? `Share “${displayName}”`
      : "Share file";

  const load = useCallback(
    () => api<Share[]>(`/shares?${query}`).then(setShares).catch(onError),
    [query, onError],
  );
  useEffect(() => { load(); }, [load]);

  async function toggleWatermark() {
    if (!onToggleWatermark || wmBusy) return;
    setWmBusy(true);
    try {
      await onToggleWatermark();
    } finally {
      setWmBusy(false);
    }
  }

  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const days = Number(form.get("days"));
    setBusy(true);
    setNotice(null);
    try {
      const to = String(form.get("email"));
      const chosen = canProof ? mode : "original";
      const r = await post<{ link: string; emailed: boolean }>("/shares", {
        ...(gallery ? { folder_id: target.id } : { package_id: target.id }),
        recipient_email: to,
        max_downloads: Number(form.get("max")),
        expires_at: new Date(Date.now() + days * 86_400_000).toISOString(),
        email_link: canEmail && form.get("notify") === "on",
        mode: chosen,
        ...(chosen === "proof" ? { proof_px: Number(form.get("proof_px")) } : {}),
      });
      setIssued({ link: r.link, to, emailed: r.emailed });
      setCopied(false);
      (e.target as HTMLFormElement).reset();
      load();
      onChanged();
    } catch (err) {
      if (isVerifyEmailRefusal(err)) {
        setNotice(`${err.message}. Untick “Email the link” to create a link you send yourself.`);
      } else {
        onError(err);
      }
    } finally {
      setBusy(false);
    }
  }

  async function rotate(s: Share) {
    if (!confirm(`Issue a new link for ${s.recipient_email}? The current link stops working.`)) return;
    try {
      const r = await post<{ link: string; emailed: boolean; email_blocked?: string }>(`/shares/${s.share_id}/rotate`);
      setIssued({ link: r.link, to: s.recipient_email, emailed: r.emailed, blocked: r.email_blocked });
      setCopied(false);
    } catch (err) {
      onError(err);
    }
  }

  async function release(s: Share) {
    const what = s.gallery ? "the full-resolution originals of every image" : "the full-resolution original";
    if (!confirm(`Release originals to ${s.recipient_email}? Their link will now deliver ${what} (still watermarked to them).`)) return;
    await api(`/shares/${s.share_id}`, { method: "PATCH", body: JSON.stringify({ mode: "original" }) }).catch(onError);
    load();
  }

  async function revoke(id: string) {
    if (!confirm("Revoke this link? It stops working immediately and cannot be restored.")) return;
    await api(`/shares/${id}`, { method: "PATCH", body: JSON.stringify({ status: "REVOKED" }) }).catch(onError);
    load();
    onChanged();
  }

  return (
    <section className="share-panel" aria-label="Share">
      <div className="page-head share-panel-head">
        <div className="titles">
          <span className="label eyebrow">Share</span>
          <h2 className="h2 share-panel-title">{heading}</h2>
        </div>
        {onClose && (
          <button type="button" className="btn secondary small" onClick={onClose}>
            Close
          </button>
        )}
      </div>

      {gallery && (
        <p className="small muted">
          Shares every ready file in this folder and its subfolders as one gallery. Files added later aren&apos;t included.
        </p>
      )}
      {target.kind === "file" && target.isImage && !wmEnabled && (
        <div className="callout">
          <p className="small">
            Notice: Watermarking is toggled off for this image. Recipients will download the original unmodified file.
          </p>
        </div>
      )}
      <form className="stack" onSubmit={create}>
        <div className="share-form">
          <label className="field">
            <span>Recipient</span>
            <input className="input" name="email" type="email" placeholder="client@example.com" required />
          </label>
          <label className="field">
            <span>{gallery ? "Downloads per file" : "Downloads"}</span>
            <input className="input" name="max" type="number" min={1} max={100} defaultValue={3} />
          </label>
          <label className="field">
            <span>Expires (days)</span>
            <input className="input" name="days" type="number" min={1} max={30} defaultValue={7} />
          </label>
          {canProof && (
            <label className="field">
              <span>Send as</span>
              <select className="input" value={mode} onChange={(e) => setMode(e.target.value as "proof" | "original")}>
                <option value="proof">{gallery ? "Proofs (images only)" : "Proof"}</option>
                <option value="original">{gallery ? "Full originals" : "Full original"}</option>
              </select>
            </label>
          )}
          {canProof && mode === "proof" && (
            <label className="field">
              <span>Proof size</span>
              <select name="proof_px" defaultValue="1200" className="input">
                <option value="800">800 px</option>
                <option value="1200">1200 px</option>
                <option value="1600">1600 px</option>
                <option value="2500">2500 px</option>
                <option value="5000">5000 px (Enterprise High-Res)</option>
              </select>
            </label>
          )}
        </div>
        <div className="share-controls">
          <div className="share-controls-options">
            {target.kind === "file" && target.isImage && onToggleWatermark && (
              <button
                type="button"
                role="switch"
                aria-checked={wmEnabled}
                className={`toggle${wmEnabled ? "" : " off"}`}
                onClick={toggleWatermark}
                disabled={wmBusy}
              >
                <i aria-hidden="true" />
                <span>Forensic watermark</span>
              </button>
            )}
            <label className="share-notify-label">
              {/* key: re-mount with the right default once verification status is known */}
              <input key={String(canEmail)} name="notify" type="checkbox" defaultChecked={canEmail} disabled={!canEmail} />
              <span>Email the link to the recipient</span>
            </label>
          </div>
          <button disabled={busy} className="btn share-submit-btn">{busy ? "Creating…" : "Create link"}</button>
        </div>
      </form>
      {!canEmail && <p className="muted small share-verify-hint">{VERIFY_HINT}</p>}
      {notice && <p className="error">{notice}</p>}

      {issued && (
        <div className="callout stack">
          <span className="note">
            {issued.emailed
              ? <>Link emailed to <b>{issued.to}</b>. </ >
              : <>Link for <b>{issued.to}</b> <b>was not emailed</b>{issued.blocked ? <> ({issued.blocked.toLowerCase()})</> : null}; send it yourself. </ >}
            It isn&apos;t stored, so this is the only time it&apos;s shown. Lost it? Use <b>New link</b>.
          </span>
          <code className="code-box">{issued.link}</code>
          <div className="row">
            <button type="button" className="btn secondary small" onClick={() => navigator.clipboard.writeText(issued.link).then(() => setCopied(true))}>
              {copied ? "Copied" : "Copy link"}
            </button>
          </div>
        </div>
      )}

      {shares.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr><th>Recipient</th><th>Sends</th><th>Status</th><th>Downloads</th><th>Expires</th><th /></tr>
            </thead>
            <tbody>
              {shares.map((s) => (
                <tr key={s.share_id}>
                  <td data-label="Recipient" className="span">
                    {s.recipient_email}
                    {s.gallery && !gallery && <div className="small muted">via gallery “{s.title}”</div>}
                  </td>
                  <td data-label="Sends">
                    <span className={`badge mode-${s.mode}`}>{s.mode === "proof" ? `proof ${s.proof_px}px` : "original"}</span>
                    {s.gallery && <div className="small muted">{s.items} files</div>}
                  </td>
                  <td data-label="Status"><span className={`badge ${s.status}`}>{s.status}</span></td>
                  <td data-label="Downloads">{s.gallery ? `${s.downloads} total · ${s.max_downloads}/file` : `${s.downloads} / ${s.max_downloads}`}</td>
                  <td data-label="Expires" className="mono">{fmtDate(s.expires_at)}</td>
                  <td className="num">
                    {s.status === "ACTIVE" && (
                      <div className="row">
                        {s.mode === "proof" && <button type="button" className="btn small" onClick={() => release(s)}>Release originals</button>}
                        <button type="button" className="btn secondary small" onClick={() => rotate(s)}>New link</button>
                        <button type="button" className="btn danger small" onClick={() => revoke(s.share_id)}>Revoke</button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
