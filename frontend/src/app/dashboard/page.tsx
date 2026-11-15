"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useRef, useState } from "react";
import SharePanel from "@/components/SharePanel";
import VerifyEmailBanner from "@/components/VerifyEmailBanner";
import { api, post } from "@/lib/api";
import { ConsentBanner } from "./components/ConsentBanner";
import { FileRow } from "./components/FileRow";
import { FolderRow } from "./components/FolderRow";
import type { FileItem, Folder } from "./components/types";
import { UploadsList } from "./components/UploadsList";
import { useDashboardData } from "./components/useDashboardData";
import { useUploadManager } from "./components/useUploadManager";
import { DashboardSkeleton } from "@/components/skeleton/Skeleton";

export default function DashboardPage() {
  // useSearchParams needs a Suspense boundary for static rendering
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <FileBrowser />
    </Suspense>
  );
}

function FileBrowser() {
  const router = useRouter();
  const folderId = useSearchParams().get("folder");
  const { email, folders, files, hasMore, loadingMore, loadMore, path, error, refresh, guard } =
    useDashboardData(folderId);

  const [dragging, setDragging] = useState(false);
  const [rightsOk, setRightsOk] = useState(false);
  const [termsOk, setTermsOk] = useState(false);
  const [sharing, setSharing] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const { uploads, uploadAll, dismissUpload } = useUploadManager({
    folderId,
    rightsOk,
    termsOk,
    refresh,
    guard,
  });

  const open = (id: string | null) => router.push(id ? `/dashboard?folder=${id}` : "/dashboard");

  async function newFolder() {
    const name = prompt("Folder name");
    if (!name?.trim()) return;
    await post("/folders", { name, parent_id: folderId }).then(refresh).catch(guard);
  }

  async function renameFolder(f: Folder) {
    const name = prompt("Rename folder", f.name);
    if (!name?.trim() || name === f.name) return;
    await api(`/folders/${f.folder_id}`, { method: "PATCH", body: JSON.stringify({ name }) })
      .then(refresh)
      .catch(guard);
  }

  async function deleteFolder(f: Folder) {
    if (!confirm(`Delete "${f.name}" and everything inside it? Files are crypto-shredded and share links stop working.`)) return;
    await api(`/folders/${f.folder_id}`, { method: "DELETE" }).then(refresh).catch(guard);
  }

  async function renameFile(f: FileItem) {
    const name = prompt("Rename file", f.file_name);
    if (!name?.trim() || name === f.file_name) return;
    await api(`/transfers/${f.package_id}`, { method: "PATCH", body: JSON.stringify({ file_name: name }) })
      .then(refresh)
      .catch(guard);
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

  const empty = folders.length === 0 && files.length === 0;

  if (email === null) return <DashboardSkeleton />;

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

      <VerifyEmailBanner />

      <ConsentBanner
        rightsOk={rightsOk}
        termsOk={termsOk}
        onRightsChange={setRightsOk}
        onTermsChange={setTermsOk}
      />

      {error && <p className="error" style={{ marginTop: 12 }}>{error}</p>}

      {folderId && sharing === folderId && (
        <section className="card">
          <h2 style={{ marginBottom: 4 }}>Share &ldquo;{path[path.length - 1]?.name ?? "this folder"}&rdquo; as a gallery</h2>
          <SharePanel target={{ kind: "folder", id: folderId }} onChanged={refresh} onError={guard} />
        </section>
      )}

      <UploadsList uploads={uploads} onDismiss={dismissUpload} />

      <section className={`card files ${dragging ? "dropping" : ""}`}>
        {empty ? (
          <div className="empty">
            <p><b>{dragging ? "Drop to upload" : "This folder is empty"}</b></p>
            <p className="muted">Drag files here, or use Upload. Every file is encrypted on our servers with its own key.</p>
          </div>
        ) : (
          <ul className="file-list">
            {folders.map((f) => (
              <FolderRow
                key={f.folder_id}
                folder={f}
                folderId={folderId}
                sharing={sharing === f.folder_id}
                onOpen={open}
                onToggleShare={() => setSharing(sharing === f.folder_id ? null : f.folder_id)}
                onMove={(t) => move("folder", f.folder_id, t)}
                onRename={() => renameFolder(f)}
                onDelete={() => deleteFolder(f)}
                onChanged={refresh}
                onError={guard}
              />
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
        {hasMore && (
          <div style={{ padding: "16px", textAlign: "center", borderTop: "1px solid var(--border)" }}>
            <button
              type="button"
              className="secondary small"
              onClick={loadMore}
              disabled={loadingMore}
            >
              {loadingMore ? "Loading more files…" : `Load more files (${files.length} loaded)`}
            </button>
          </div>
        )}
      </section>

      <p className="muted" style={{ fontSize: 13, marginTop: 24 }}>
        Files are encrypted with keys only your signed-in session can open. Shared images are watermarked per
        recipient. <Link href="/">About</Link>
      </p>
    </main>
  );
}
