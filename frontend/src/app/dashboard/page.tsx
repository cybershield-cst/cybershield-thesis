"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import SharePanel from "@/components/SharePanel";
import { api, API_URL, ApiError, formatBytes, post } from "@/lib/api";

type FileItem = {
  package_id: string;
  file_name: string;
  file_size_bytes: number;
  status: "PROCESSING" | "READY" | "FAILED" | "EXPIRED";
  created_at: string;
  active_shares: number;
  folder_id: string | null;
  is_image: boolean;
  watermark_enabled: boolean;
  shareable: boolean; // owner confirmed rights + accepted the Terms
};

type Folder = { folder_id: string; name: string; parent_id: string | null };

type Upload = { id: string; name: string; progress: number; state: "uploading" | "processing" | "done" | "error"; error?: string };

const fmtDate = (s: string) =>
  new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

export default function DashboardPage() {
  // useSearchParams needs a Suspense boundary for static rendering
  return (
    <Suspense fallback={<main><p className="muted">Loading…</p></main>}>
      <FileBrowser />
    </Suspense>
  );
}

function FileBrowser() {
  const router = useRouter();
  const folderId = useSearchParams().get("folder");
  const [email, setEmail] = useState<string | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [files, setFiles] = useState<FileItem[]>([]);
  const [path, setPath] = useState<Folder[]>([]);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [dragging, setDragging] = useState(false);
  // Rights confirmation for new uploads. Without both, files are stored but can't be shared.
  const [rightsOk, setRightsOk] = useState(false);
  const [termsOk, setTermsOk] = useState(false);
  const [sharing, setSharing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  // Any 401 means the session (or its in-RAM key) is gone: sign in again
  const guard = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) router.push("/login");
      else setError((err as Error).message);
    },
    [router],
  );

  const q = folderId ? `?folder_id=${folderId}` : "";
  const refresh = useCallback(() => {
    api<Folder[]>(`/folders${folderId ? `?parent_id=${folderId}` : ""}`).then(setFolders).catch(guard);
    api<FileItem[]>(`/transfers${q}`).then(setFiles).catch(guard);
  }, [folderId, q, guard]);

  useEffect(() => {
    api<{ email: string }>("/auth/me").then((me) => setEmail(me.email)).catch(guard);
  }, [guard]);

  useEffect(() => {
    setSharing(null);
    setError(null);
    refresh();
    if (folderId) api<Folder[]>(`/folders/${folderId}/path`).then(setPath).catch(guard);
    else setPath([]);
  }, [folderId, refresh, guard]);

  // Poll while the worker is still processing something here
  useEffect(() => {
    if (!files.some((f) => f.status === "PROCESSING")) return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [files, refresh]);

  const open = (id: string | null) => router.push(id ? `/dashboard?folder=${id}` : "/dashboard");

  function patchUpload(id: string, change: Partial<Upload>) {
    setUploads((list) => list.map((u) => (u.id === id ? { ...u, ...change } : u)));
  }

  async function uploadOne(file: File) {
    const id = crypto.randomUUID();
    setUploads((list) => [...list, { id, name: file.name, progress: 0, state: "uploading" }]);
    try {
      const r = await post<{ package_id: string; upload_url: string }>("/transfers", {
        file_name: file.name,
        file_size_bytes: file.size,
        folder_id: folderId,
        rights_confirmed: rightsOk,
        accept_terms: termsOk,
      });
      // XHR rather than fetch: fetch can't report upload progress
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("PUT", r.upload_url);
        xhr.upload.onprogress = (e) => e.lengthComputable && patchUpload(id, { progress: e.loaded / e.total });
        xhr.onload = () => (xhr.status < 300 ? resolve() : reject(new Error(`Storage rejected upload (${xhr.status})`)));
        xhr.onerror = () => reject(new Error("Network error during upload"));
        xhr.send(file);
      });
      patchUpload(id, { progress: 1, state: "processing" });
      await post(`/transfers/${r.package_id}/complete`);
      patchUpload(id, { state: "done" });
      refresh();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return guard(err);
      patchUpload(id, { state: "error", error: (err as Error).message });
    }
  }

  function uploadAll(list: FileList | File[]) {
    // Sequential keeps server load and memory predictable for large batches
    Array.from(list).reduce((chain, f) => chain.then(() => uploadOne(f)), Promise.resolve());
  }

  async function newFolder() {
    const name = prompt("Folder name");
    if (!name?.trim()) return;
    await post("/folders", { name, parent_id: folderId }).then(refresh).catch(guard);
  }

  async function renameFolder(f: Folder) {
    const name = prompt("Rename folder", f.name);
    if (!name?.trim() || name === f.name) return;
    await api(`/folders/${f.folder_id}`, { method: "PATCH", body: JSON.stringify({ name }) }).then(refresh).catch(guard);
  }

  async function deleteFolder(f: Folder) {
    if (!confirm(`Delete "${f.name}" and everything inside it? Files are crypto-shredded and share links stop working.`)) return;
    await api(`/folders/${f.folder_id}`, { method: "DELETE" }).then(refresh).catch(guard);
  }

  async function renameFile(f: FileItem) {
    const name = prompt("Rename file", f.file_name);
    if (!name?.trim() || name === f.file_name) return;
    await api(`/transfers/${f.package_id}`, { method: "PATCH", body: JSON.stringify({ file_name: name }) })
      .then(refresh).catch(guard);
  }

  async function deleteFile(f: FileItem) {
    if (!confirm(`Delete ${f.file_name}? Share links stop working and the file is crypto-shredded.`)) return;
    await api(`/transfers/${f.package_id}`, { method: "DELETE" }).then(refresh).catch(guard);
  }

  async function toggleWatermark(f: FileItem) {
    try {
      const next = f.watermark_enabled === false;
      await api(`/transfers/${f.package_id}`, {
        method: "PATCH",
        body: JSON.stringify({ watermark_enabled: next }),
      });
      refresh();
    } catch (err) {
      guard(err);
    }
  }

  async function move(kind: "file" | "folder", id: string, target: string) {
    const url = kind === "file" ? `/transfers/${id}` : `/folders/${id}`;
    const key = kind === "file" ? "folder_id" : "parent_id";
    await api(url, { method: "PATCH", body: JSON.stringify({ [key]: target }) }).then(refresh).catch(guard);
  }

  const activeUploads = uploads.filter((u) => u.state !== "done");
  const empty = folders.length === 0 && files.length === 0;

  if (email === null) return <main><p className="muted">Loading…</p></main>;

  return (
    <main
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }}
      onDrop={(e) => { e.preventDefault(); setDragging(false); if (e.dataTransfer.files.length) uploadAll(e.dataTransfer.files); }}
    >
      <nav className="top">
        <div>
          <span className="eyebrow">{email}</span>
          <h1>Files</h1>
        </div>
      </nav>

      <div className="toolbar">
        <nav className="crumbs" aria-label="Folder path">
          <button className="crumb" onClick={() => open(null)}>My files</button>
          {path.map((f) => (
            <span key={f.folder_id} className="row" style={{ gap: 6 }}>
              <span className="muted">/</span>
              <button className="crumb" onClick={() => open(f.folder_id)}>{f.name}</button>
            </span>
          ))}
        </nav>
        <div className="actions">
          {folderId && (
            <button className="secondary small" onClick={() => setSharing(sharing === folderId ? null : folderId)}>
              {sharing === folderId ? "Close sharing" : "Share this folder"}
            </button>
          )}
          <button className="secondary small" onClick={newFolder}>New folder</button>
          <button className="small" onClick={() => fileInput.current?.click()}>Upload</button>
          <input
            ref={fileInput} type="file" multiple hidden
            onChange={(e) => { if (e.target.files) uploadAll(e.target.files); e.target.value = ""; }}
          />
        </div>
      </div>

      <div className={`consent ${rightsOk && termsOk ? "ok" : ""}`}>
        <label className="check-row">
          <input type="checkbox" checked={rightsOk} onChange={(e) => setRightsOk(e.target.checked)} />
          I own the images I upload, or hold a licence to distribute them
        </label>
        <label className="check-row">
          <input type="checkbox" checked={termsOk} onChange={(e) => setTermsOk(e.target.checked)} />
          <span>I agree to the terms of use</span>
        </label>
        {!(rightsOk && termsOk) && (
          <span className="muted small-print">
            Without both, uploads are stored but can&apos;t be shared (no watermarked delivery). You can confirm later per file.
          </span>
        )}
      </div>

      {error && <p className="error" style={{ marginTop: 12 }}>{error}</p>}

      {folderId && sharing === folderId && (
        <section className="card">
          <h2 style={{ marginBottom: 4 }}>Share &ldquo;{path[path.length - 1]?.name ?? "this folder"}&rdquo; as a gallery</h2>
          <SharePanel target={{ kind: "folder", id: folderId }} onChanged={refresh} onError={guard} />
        </section>
      )}

      {activeUploads.length > 0 && (
        <div className="card uploads">
          {activeUploads.map((u) => (
            <div key={u.id} className="upload-row">
              <span className="name">{u.name}</span>
              {u.state === "error" ? (
                <span className="error">{u.error}</span>
              ) : (
                <>
                  <div className="bar"><div style={{ width: `${Math.round(u.progress * 100)}%` }} /></div>
                  <span className="eyebrow" style={{ margin: 0 }}>
                    {u.state === "processing" ? "Encrypting" : `${Math.round(u.progress * 100)}%`}
                  </span>
                </>
              )}
              {u.state === "error" && (
                <button className="secondary small" onClick={() => setUploads((l) => l.filter((x) => x.id !== u.id))}>Dismiss</button>
              )}
            </div>
          ))}
        </div>
      )}

      <section className={`card files ${dragging ? "dropping" : ""}`}>
        {empty ? (
          <div className="empty">
            <p><b>{dragging ? "Drop to upload" : "This folder is empty"}</b></p>
            <p className="muted">Drag files here, or use Upload. Everything is encrypted before it&apos;s stored.</p>
          </div>
        ) : (
          <ul className="file-list">
            {folders.map((f) => (
              <li key={f.folder_id} className="file-row">
                <button className="thumb folder" onClick={() => open(f.folder_id)} aria-label={`Open ${f.name}`}>
                  <FolderIcon />
                </button>
                <button className="file-name link-like" onClick={() => open(f.folder_id)}>{f.name}</button>
                <span className="meta muted">Folder</span>
                <div className="row-actions">
                  <button className="secondary small" onClick={() => setSharing(sharing === f.folder_id ? null : f.folder_id)}>
                    {sharing === f.folder_id ? "Close" : "Share gallery"}
                  </button>
                  <MoveMenu currentParent={folderId} excludeId={f.folder_id} onPick={(t) => move("folder", f.folder_id, t)} onError={guard} />
                  <button className="secondary small" onClick={() => renameFolder(f)}>Rename</button>
                  <button className="danger small" onClick={() => deleteFolder(f)}>Delete</button>
                </div>
                {sharing === f.folder_id && (
                  <div className="share-drawer">
                    <SharePanel target={{ kind: "folder", id: f.folder_id }} onChanged={refresh} onError={guard} />
                  </div>
                )}
              </li>
            ))}
            {files.map((f) => (
              <FileRow
                key={f.package_id}
                file={f}
                folderId={folderId}
                sharing={sharing === f.package_id}
                onShare={() => setSharing(sharing === f.package_id ? null : f.package_id)}
                onToggleWatermark={() => toggleWatermark(f)}
                onRename={() => renameFile(f)}
                onDelete={() => deleteFile(f)}
                onMove={(t) => move("file", f.package_id, t)}
                onChanged={refresh}
                onError={guard}
              />
            ))}
          </ul>
        )}
      </section>


      <p className="muted" style={{ fontSize: 13, marginTop: 24 }}>
        Files are encrypted with keys only your signed-in session can open. Shared images are watermarked per
        recipient. <Link href="/">About</Link>
      </p>
    </main>
  );
}

function FileRow(props: {
  file: FileItem; folderId: string | null; sharing: boolean;
  onShare: () => void; onToggleWatermark: () => void; onRename: () => void; onDelete: () => void; onMove: (target: string) => void;
  onChanged: () => void; onError: (e: unknown) => void;
}) {
  const f = props.file;
  const ready = f.status === "READY";
  const [confirming, setConfirming] = useState(false);
  const content = `${API_URL}/transfers/${f.package_id}/content`;
  return (
    <li className={`file-row ${props.sharing ? "open" : ""}`}>
      <a className="thumb" href={ready ? `${content}?inline=true` : undefined} target="_blank" rel="noreferrer">
        {ready && f.is_image ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={`${API_URL}/transfers/${f.package_id}/preview`} alt="" loading="lazy" />
        ) : (
          <span className="ext">{extension(f.file_name)}</span>
        )}
      </a>
      <span className="file-name">
        <span className="name-text" title={f.file_name}>{f.file_name}</span>
        {f.active_shares > 0 && <span className="shared-tag">Shared · {f.active_shares}</span>}
        {ready && !f.shareable && <span className="shared-tag not-shareable">Not shareable</span>}
        {ready && f.is_image && (
          <span className={`shared-tag ${f.watermark_enabled !== false ? "wm-tag-on" : "wm-tag-off"}`}>
            {f.watermark_enabled !== false ? "Watermarked" : "Original only"}
          </span>
        )}
      </span>
      <span className="meta muted">
        {ready ? `${formatBytes(f.file_size_bytes)} · ${fmtDate(f.created_at)}` : <span className={`badge ${f.status}`}>{f.status}</span>}
      </span>
      <div className="row-actions">
        {ready && f.is_image && (
          <button
            type="button"
            className={`toggle-wm-btn ${f.watermark_enabled !== false ? "active" : "inactive"}`}
            onClick={props.onToggleWatermark}
            title={f.watermark_enabled !== false ? "Watermarking is ON: click to turn OFF (delivers original file unchanged)" : "Watermarking is OFF: click to turn ON"}
          >
            <span className="toggle-wm-dot" />
            <span className="toggle-wm-text">{f.watermark_enabled !== false ? "WM: On" : "WM: Off"}</span>
          </button>
        )}
        {ready && <a className="button secondary small" href={content}>Download</a>}
        {ready && f.shareable && <button className="secondary small" onClick={props.onShare}>{props.sharing ? "Close" : "Share"}</button>}
        {ready && !f.shareable && (
          <button className="small" onClick={() => setConfirming(!confirming)}>{confirming ? "Close" : "Confirm rights"}</button>
        )}
        <MoveMenu currentParent={props.folderId} onPick={props.onMove} onError={props.onError} />
        <button className="secondary small" onClick={props.onRename}>Rename</button>
        <button className="danger small" onClick={props.onDelete}>Delete</button>
      </div>
      {props.sharing && f.shareable && (
        <div className="share-drawer">
          <SharePanel
            target={{
              kind: "file",
              id: f.package_id,
              isImage: f.is_image,
              watermarkEnabled: f.watermark_enabled !== false,
            }}
            onChanged={props.onChanged}
            onError={props.onError}
          />
        </div>
      )}
      {confirming && !f.shareable && (
        <div className="share-drawer">
          <ConfirmRights packageId={f.package_id} onDone={() => { setConfirming(false); props.onChanged(); }} onError={props.onError} />
        </div>
      )}
    </li>
  );
}

/** "Move" button that loads the folder list on first open and moves on selection. */
function MoveMenu({ currentParent, excludeId, onPick, onError }: {
  currentParent: string | null; excludeId?: string; onPick: (target: string) => void; onError: (e: unknown) => void;
}) {
  const [all, setAll] = useState<Folder[] | null>(null);

  if (all === null) {
    return (
      <button className="secondary small" onClick={() => api<Folder[]>("/folders/all").then(setAll).catch(onError)}>
        Move
      </button>
    );
  }
  // Show each folder with its full path; hide the item's own folder (and itself for folders)
  const byId = new Map(all.map((f) => [f.folder_id, f]));
  const label = (f: Folder): string => (f.parent_id && byId.get(f.parent_id) ? `${label(byId.get(f.parent_id)!)} / ` : "") + f.name;
  const options = all
    .filter((f) => f.folder_id !== currentParent && f.folder_id !== excludeId)
    .map((f) => ({ id: f.folder_id, label: label(f) }))
    .sort((a, b) => a.label.localeCompare(b.label));

  return (
    <select
      className="move-select" autoFocus defaultValue=""
      onBlur={() => setAll(null)}
      onChange={(e) => { const v = e.target.value; setAll(null); if (v) onPick(v); }}
    >
      <option value="" disabled>Move to…</option>
      {currentParent !== null && <option value="root">My files (top level)</option>}
      {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
    </select>
  );
}

function extension(name: string) {
  const m = name.match(/\.([a-z0-9]{1,5})$/i);
  return m ? m[1].toUpperCase() : "FILE";
}

function FolderIcon() {
  return (
    <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
      <path d="M3 6.5A1.5 1.5 0 0 1 4.5 5h4.2l2 2h8.8A1.5 1.5 0 0 1 21 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z" fill="currentColor" />
    </svg>
  );
}

/** Confirm rights for a file uploaded without confirmation; makes it shareable. */
function ConfirmRights({ packageId, onDone, onError }: { packageId: string; onDone: () => void; onError: (e: unknown) => void }) {
  const [rights, setRights] = useState(false);
  const [terms, setTerms] = useState(false);
  const [busy, setBusy] = useState(false);

  async function confirm() {
    setBusy(true);
    try {
      await post(`/transfers/${packageId}/confirm-rights`, { rights_confirmed: rights, accept_terms: terms });
      onDone();
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack" style={{ gap: 10, padding: "6px 0" }}>
      <p className="muted small-print" style={{ margin: 0 }}>
        This file can&apos;t be shared until you confirm your rights to it.
      </p>
      <label className="check-row">
        <input type="checkbox" checked={rights} onChange={(e) => setRights(e.target.checked)} />
        I own this image, or hold a licence to distribute it
      </label>
      <label className="check-row">
        <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} />
        <span>I agree to the terms of use</span>
      </label>
      <button className="small" style={{ alignSelf: "flex-start" }} disabled={!rights || !terms || busy} onClick={confirm}>
        {busy ? "Confirming…" : "Confirm and make shareable"}
      </button>
    </div>
  );
}
