"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, post } from "@/lib/api";
import { copyLabel, useCopy } from "@/lib/clipboard";
import { askConfirm } from "@/lib/dialog";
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

const isVerifyEmailRefusal = (err: unknown): err is ApiError =>
  err instanceof ApiError && err.status === 403 && /verify your email/i.test(err.message);

function resolveHeading(gallery: boolean, displayName?: string): string {
  if (gallery) {
    return displayName ? `Share “${displayName}” as a gallery` : "Share folder as a gallery";
  }
  return displayName ? `Share “${displayName}”` : "Share file";
}

function resolveWatermarkEnabled(target: ShareTarget): boolean {
  if (target.kind !== "file") return true;
  return target.watermarkEnabled ?? true;
}

function buildSharePayload(
  form: FormData,
  target: ShareTarget,
  canProof: boolean,
  mode: "proof" | "original",
  canEmail: boolean,
) {
  const chosen = canProof ? mode : "original";
  const targetRef = target.kind === "folder" ? { folder_id: target.id } : { package_id: target.id };
  const proofField = chosen === "proof" ? { proof_px: Number(form.get("proof_px")) } : {};
  return {
    ...targetRef,
    recipient_email: String(form.get("email")),
    max_downloads: Number(form.get("max")),
    expires_at: new Date(Date.now() + Number(form.get("days")) * 86_400_000).toISOString(),
    email_link: canEmail && form.get("notify") === "on",
    mode: chosen,
    ...proofField,
  };
}

function IssuedCallout({ issued }: { issued: Issued }) {
  const { state, copy } = useCopy();
  const linkRef = useRef<HTMLElement>(null);

  return (
    <div className="callout stack">
      <span className="note">
        {issued.emailed ? (
          <>Link emailed to <b>{issued.to}</b>. </>
        ) : (
          <>
            Link for <b>{issued.to}</b> <b>was not emailed</b>
            {issued.blocked ? <> ({issued.blocked.toLowerCase()})</> : null}; send it yourself.{" "}
          </>
        )}
        It isn&apos;t stored, so this is the only time it&apos;s shown. Lost it? Use <b>New link</b>.
      </span>
      <code className="code-box" ref={linkRef}>{issued.link}</code>
      <div className="row">
        <button type="button" className="btn secondary small" onClick={() => copy(issued.link, linkRef.current)}>
          {copyLabel(state, "Copy link")}
        </button>
      </div>
    </div>
  );
}

function ShareRowActions({
  share,
  onRelease,
  onRotate,
  onRevoke,
}: {
  share: Share;
  onRelease: (s: Share) => void;
  onRotate: (s: Share) => void;
  onRevoke: (id: string) => void;
}) {
  if (share.status !== "ACTIVE") return null;
  return (
    <div className="row">
      {share.mode === "proof" && (
        <button type="button" className="btn small" onClick={() => onRelease(share)}>Release originals</button>
      )}
      <button type="button" className="btn secondary small" onClick={() => onRotate(share)}>New link</button>
      <button type="button" className="btn danger small" onClick={() => onRevoke(share.share_id)}>Revoke</button>
    </div>
  );
}

function ShareHistoryTable({
  shares,
  gallery,
  onRelease,
  onRotate,
  onRevoke,
}: {
  shares: Share[];
  gallery: boolean;
  onRelease: (s: Share) => void;
  onRotate: (s: Share) => void;
  onRevoke: (id: string) => void;
}) {
  if (shares.length === 0) return null;
  return (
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
              <td data-label="Downloads">
                {s.gallery ? `${s.downloads} total · ${s.max_downloads}/file` : `${s.downloads} / ${s.max_downloads}`}
              </td>
              <td data-label="Expires" className="mono">{fmtDate(s.expires_at)}</td>
              <td className="num">
                <ShareRowActions share={s} onRelease={onRelease} onRotate={onRotate} onRevoke={onRevoke} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ProofFields({
  canProof,
  gallery,
  mode,
  onModeChange,
}: {
  canProof: boolean;
  gallery: boolean;
  mode: "proof" | "original";
  onModeChange: (m: "proof" | "original") => void;
}) {
  if (!canProof) return null;
  return (
    <>
      <label className="field">
        <span>Send as</span>
        <select className="input" value={mode} onChange={(e) => onModeChange(e.target.value as "proof" | "original")}>
          <option value="proof">{gallery ? "Proofs (images only)" : "Proof"}</option>
          <option value="original">{gallery ? "Full originals" : "Full original"}</option>
        </select>
      </label>
      {mode === "proof" && (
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
    </>
  );
}

function WatermarkToggle({
  show,
  enabled,
  busy,
  onToggle,
}: {
  show: boolean;
  enabled: boolean;
  busy: boolean;
  onToggle: () => void;
}) {
  if (!show) return null;
  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      className={`toggle${enabled ? "" : " off"}`}
      onClick={onToggle}
      disabled={busy}
    >
      <i aria-hidden="true" />
      <span>Forensic watermark</span>
    </button>
  );
}

function ShareNotices({ gallery, watermarkOff }: { gallery: boolean; watermarkOff: boolean }) {
  return (
    <>
      {gallery && (
        <p className="small muted">
          Shares every ready file in this folder and its subfolders as one gallery. Files added later aren&apos;t included.
        </p>
      )}
      {watermarkOff && (
        <div className="callout">
          <p className="small">
            Notice: Watermarking is toggled off for this image. Recipients will download the original unmodified file.
          </p>
        </div>
      )}
    </>
  );
}

function ShareForm({
  gallery,
  canProof,
  mode,
  onModeChange,
  canEmail,
  busy,
  showWmToggle,
  wmEnabled,
  wmBusy,
  onToggleWatermark,
  onSubmit,
}: {
  gallery: boolean;
  canProof: boolean;
  mode: "proof" | "original";
  onModeChange: (m: "proof" | "original") => void;
  canEmail: boolean;
  busy: boolean;
  showWmToggle: boolean;
  wmEnabled: boolean;
  wmBusy: boolean;
  onToggleWatermark: () => void;
  onSubmit: (e: React.FormEvent<HTMLFormElement>) => void;
}) {
  return (
    <form className="stack" onSubmit={onSubmit}>
      <div className="share-form">
        <label className="field">
          <span>Recipient</span>
          <input className="input" name="email" type="email" placeholder="client@example.com" required />
        </label>
        <label className="field">
          <span>{gallery ? "Downloads per file" : "Downloads"}</span>
          <input className="input" name="max" type="number" min={1} max={100} defaultValue={3} required />
        </label>
        <label className="field">
          <span>Expires (days)</span>
          <input className="input" name="days" type="number" min={1} max={30} defaultValue={7} required />
        </label>
        <ProofFields canProof={canProof} gallery={gallery} mode={mode} onModeChange={onModeChange} />
      </div>
      <div className="share-controls">
        <div className="share-controls-options">
          <WatermarkToggle show={showWmToggle} enabled={wmEnabled} busy={wmBusy} onToggle={onToggleWatermark} />
          <label className="share-notify-label">
            {/* key: re-mount with the right default once verification status is known */}
            <input key={String(canEmail)} name="notify" type="checkbox" defaultChecked={canEmail} disabled={!canEmail} />
            <span>Email the link to the recipient</span>
          </label>
        </div>
        <button disabled={busy} className="btn share-submit-btn">{busy ? "Creating…" : "Create link"}</button>
      </div>
    </form>
  );
}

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
  const emailVerified = useEmailVerified();
  const canEmail = emailVerified !== false;
  const [busy, setBusy] = useState(false);
  const [wmBusy, setWmBusy] = useState(false);
  const [mode, setMode] = useState<"proof" | "original">("proof");

  const gallery = target.kind === "folder";
  const wmEnabled = resolveWatermarkEnabled(target);
  const canProof = gallery || (target.kind === "file" && target.isImage && wmEnabled);
  const query = gallery ? `folder_id=${target.id}` : `package_id=${target.id}`;
  const heading = resolveHeading(gallery, title ?? target.name);

  const load = useCallback(
    () => api<Share[]>(`/shares?${query}`).then(setShares).catch(onError),
    [query, onError],
  );
  useEffect(() => { load(); }, [load]);

  async function toggleWatermark() {
    if (!onToggleWatermark || wmBusy) return;
    setWmBusy(true);
    try { await onToggleWatermark(); } finally { setWmBusy(false); }
  }

  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const formEl = e.currentTarget;
    const payload = buildSharePayload(new FormData(formEl), target, canProof, mode, canEmail);
    setBusy(true);
    setNotice(null);
    try {
      const r = await post<{ link: string; emailed: boolean }>("/shares", payload);
      setIssued({ link: r.link, to: payload.recipient_email, emailed: r.emailed });
      formEl.reset();
      load();
      onChanged();
    } catch (err) {
      if (isVerifyEmailRefusal(err)) setNotice(`${err.message}. Untick “Email the link” to create a link you send yourself.`);
      else onError(err);
    } finally {
      setBusy(false);
    }
  }

  async function rotate(s: Share) {
    const message = `Issue a new link for ${s.recipient_email}? The current link stops working.`;
    if (!(await askConfirm(message, { confirmLabel: "New link" }))) return;
    try {
      const r = await post<{ link: string; emailed: boolean; email_blocked?: string }>(`/shares/${s.share_id}/rotate`);
      setIssued({ link: r.link, to: s.recipient_email, emailed: r.emailed, blocked: r.email_blocked });
    } catch (err) { onError(err); }
  }

  async function release(s: Share) {
    const what = s.gallery ? "the full-resolution originals of every image" : "the full-resolution original";
    const message = `Release originals to ${s.recipient_email}? Their link will now deliver ${what} (still watermarked to them).`;
    if (!(await askConfirm(message, { confirmLabel: "Release" }))) return;
    await api(`/shares/${s.share_id}`, { method: "PATCH", body: JSON.stringify({ mode: "original" }) }).catch(onError);
    load();
  }

  async function revoke(id: string) {
    const message = "Revoke this link? It stops working immediately and cannot be restored.";
    if (!(await askConfirm(message, { confirmLabel: "Revoke", danger: true }))) return;
    await api(`/shares/${id}`, { method: "PATCH", body: JSON.stringify({ status: "REVOKED" }) }).catch(onError);
    load();
    onChanged();
  }

  const isImgFile = target.kind === "file" && target.isImage;

  return (
    <section className="share-panel" aria-label="Share">
      <div className="page-head share-panel-head">
        <div className="titles">
          <span className="label eyebrow">Share</span>
          <h2 className="h2 share-panel-title">{heading}</h2>
        </div>
        {onClose && <button type="button" className="btn secondary small" onClick={onClose}>Close</button>}
      </div>

      <ShareNotices gallery={gallery} watermarkOff={isImgFile && !wmEnabled} />
      <ShareForm
        gallery={gallery}
        canProof={canProof}
        mode={mode}
        onModeChange={setMode}
        canEmail={canEmail}
        busy={busy}
        showWmToggle={isImgFile && Boolean(onToggleWatermark)}
        wmEnabled={wmEnabled}
        wmBusy={wmBusy}
        onToggleWatermark={toggleWatermark}
        onSubmit={create}
      />
      {!canEmail && <p className="muted small share-verify-hint">{VERIFY_HINT}</p>}
      {notice && <p className="error">{notice}</p>}
      {issued && <IssuedCallout key={issued.link} issued={issued} />}
      <ShareHistoryTable shares={shares} gallery={gallery} onRelease={release} onRotate={rotate} onRevoke={revoke} />
    </section>
  );
}
