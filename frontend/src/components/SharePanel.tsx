"use client";

import { useCallback, useEffect, useState } from "react";
import { api, post } from "@/lib/api";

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
export type ShareTarget = { kind: "file"; id: string; isImage: boolean; watermarkEnabled?: boolean } | { kind: "folder"; id: string };

const fmtDate = (s: string) => new Date(s).toLocaleString();

export default function SharePanel({ target, onChanged, onError }: {
  target: ShareTarget; onChanged: () => void; onError: (e: unknown) => void;
}) {
  const [shares, setShares] = useState<Share[]>([]);
  const [issued, setIssued] = useState<{ link: string; to: string; emailed: boolean } | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"proof" | "original">("proof");

  const gallery = target.kind === "folder";
  const wmEnabled = target.kind === "file" ? (target.watermarkEnabled ?? true) : true;
  // Folders may hold images: offer proofs (non-images and unwatermarked images are delivered as originals)
  const canProof = gallery || (target.isImage && wmEnabled);
  const query = gallery ? `folder_id=${target.id}` : `package_id=${target.id}`;

  const load = useCallback(
    () => api<Share[]>(`/shares?${query}`).then(setShares).catch(onError),
    [query, onError],
  );
  useEffect(() => { load(); }, [load]);

  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const days = Number(form.get("days"));
    setBusy(true);
    try {
      const to = String(form.get("email"));
      const chosen = canProof ? mode : "original";
      const r = await post<{ link: string; emailed: boolean }>("/shares", {
        ...(gallery ? { folder_id: target.id } : { package_id: target.id }),
        recipient_email: to,
        max_downloads: Number(form.get("max")),
        expires_at: new Date(Date.now() + days * 86_400_000).toISOString(),
        email_link: form.get("notify") === "on",
        mode: chosen,
        ...(chosen === "proof" ? { proof_px: Number(form.get("proof_px")) } : {}),
      });
      setIssued({ link: r.link, to, emailed: r.emailed });
      setCopied(false);
      (e.target as HTMLFormElement).reset();
      load();
      onChanged();
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  }

  async function rotate(s: Share) {
    if (!confirm(`Issue a new link for ${s.recipient_email}? The current link stops working.`)) return;
    try {
      const r = await post<{ link: string; emailed: boolean }>(`/shares/${s.share_id}/rotate`);
      setIssued({ link: r.link, to: s.recipient_email, emailed: r.emailed });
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
    <div className="stack" style={{ padding: "8px 0" }}>
      {gallery && (
        <p className="muted" style={{ margin: 0, fontSize: 14 }}>
          Shares every ready file in this folder and its subfolders as one gallery. Files added later aren&apos;t included.
        </p>
      )}
      {target.kind === "file" && target.isImage && !wmEnabled && (
        <p className="muted" style={{ margin: 0, fontSize: 13, color: "var(--accent, #6366f1)" }}>
          Notice: Watermarking is toggled off for this image. Recipients will download the original unmodified file.
        </p>
      )}
      <form className="row" onSubmit={create}>
        <input name="email" type="email" placeholder="client@example.com" required style={{ flex: "1 1 200px" }} />
        <label>{gallery ? "Downloads per file" : "Downloads"}<input name="max" type="number" min={1} max={100} defaultValue={3} style={{ width: 80 }} /></label>
        <label>Expires (days)<input name="days" type="number" min={1} max={30} defaultValue={7} style={{ width: 80 }} /></label>
        {canProof && (
          <label>
            Send as
            <select className="select" value={mode} onChange={(e) => setMode(e.target.value as "proof" | "original")}>
              <option value="proof">{gallery ? "Proofs (images only)" : "Proof"}</option>
              <option value="original">{gallery ? "Full originals" : "Full original"}</option>
            </select>
          </label>
        )}
        {canProof && mode === "proof" && (
          <label>
            Proof size
            <select name="proof_px" defaultValue="1200" className="select">
              <option value="800">800 px</option>
              <option value="1200">1200 px</option>
              <option value="1600">1600 px</option>
              <option value="2500">2500 px</option>
              <option value="5000">5000 px (Enterprise High-Res)</option>
            </select>
          </label>
        )}
        <button disabled={busy} style={{ alignSelf: "flex-end" }}>{busy ? "Creating…" : "Create link"}</button>
        <label className="row" style={{ flexDirection: "row", alignItems: "center", flexBasis: "100%" }}>
          <input name="notify" type="checkbox" defaultChecked style={{ width: 16, height: 16 }} />
          Email the link to the recipient
        </label>
      </form>

      {issued && (
        <div className="callout stack">
          <span className="note">
            {issued.emailed
              ? <>Link emailed to <b>{issued.to}</b>. </>
              : <>Link for <b>{issued.to}</b> <b>was not emailed</b>; send it yourself. </>}
            It isn&apos;t stored, so this is the only time it&apos;s shown. Lost it? Use <b>New link</b>.
          </span>
          <code className="link">{issued.link}</code>
          <div className="row">
            <button className="secondary small" onClick={() => navigator.clipboard.writeText(issued.link).then(() => setCopied(true))}>
              {copied ? "Copied" : "Copy link"}
            </button>
          </div>
        </div>
      )}

      {shares.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Recipient</th><th>Sends</th><th>Status</th><th>Downloads</th><th>Expires</th><th /></tr>
            </thead>
            <tbody>
              {shares.map((s) => (
                <tr key={s.share_id}>
                  <td>
                    {s.recipient_email}
                    {s.gallery && !gallery && <div className="muted" style={{ fontSize: 12 }}>via gallery “{s.title}”</div>}
                  </td>
                  <td>
                    <span className={`badge mode-${s.mode}`}>{s.mode === "proof" ? `proof ${s.proof_px}px` : "original"}</span>
                    {s.gallery && <div className="muted" style={{ fontSize: 12 }}>{s.items} files</div>}
                  </td>
                  <td><span className={`badge ${s.status}`}>{s.status}</span></td>
                  <td>{s.gallery ? `${s.downloads} total · ${s.max_downloads}/file` : `${s.downloads} / ${s.max_downloads}`}</td>
                  <td>{fmtDate(s.expires_at)}</td>
                  <td style={{ textAlign: "right" }}>
                    {s.status === "ACTIVE" && (
                      <div className="row" style={{ justifyContent: "flex-end" }}>
                        {s.mode === "proof" && <button className="small" onClick={() => release(s)}>Release originals</button>}
                        <button className="secondary small" onClick={() => rotate(s)}>New link</button>
                        <button className="danger small" onClick={() => revoke(s.share_id)}>Revoke</button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
