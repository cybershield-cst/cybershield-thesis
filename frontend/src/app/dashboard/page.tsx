"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useRef, useState } from "react";
import { PageHead } from "@/components/Brand";
import SharePanel from "@/components/SharePanel";
import VerifyEmailBanner from "@/components/VerifyEmailBanner";
import { api, post } from "@/lib/api";
import { askConfirm, askText } from "@/lib/dialog";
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

async function promptTrimmed(message: string, fallback?: string): Promise<string | null> {
  const value = await askText(message, { initial: fallback, confirmLabel: fallback ? "Rename" : "Create" });
  if (!value?.trim() || value === fallback) return null;
  return value;
}

async function runCreateFolder(folderId: string | null, refresh: () => void, guard: (err: unknown) => void) {
  const name = await promptTrimmed("Folder name");
  if (!name) return;
  return post("/folders", { name, parent_id: folderId }).then(refresh).catch(guard);
}

async function runRenameFolder(f: Folder, refresh: () => void, guard: (err: unknown) => void) {
  const name = await promptTrimmed("Rename folder", f.name);
  if (!name) return;
  return api(`/folders/${f.folder_id}`, { method: "PATCH", body: JSON.stringify({ name }) }).then(refresh).catch(guard);
}

async function runDeleteFolder(f: Folder, refresh: () => void, guard: (err: unknown) => void) {
  const message = `Delete "${f.name}" and everything inside it? Files are crypto-shredded and share links stop working.`;
  if (!(await askConfirm(message, { confirmLabel: "Delete", danger: true }))) return;
  return api(`/folders/${f.folder_id}`, { method: "DELETE" }).then(refresh).catch(guard);
}

async function runRenameFile(f: FileItem, refresh: () => void, guard: (err: unknown) => void) {
  const name = await promptTrimmed("Rename file", f.file_name);
  if (!name) return;
  return api(`/transfers/${f.package_id}`, { method: "PATCH", body: JSON.stringify({ file_name: name }) }).then(refresh).catch(guard);
}

async function runDeleteFile(f: FileItem, refresh: () => void, guard: (err: unknown) => void) {
  const message = `Delete ${f.file_name}? Share links stop working and the file is crypto-shredded.`;
  if (!(await askConfirm(message, { confirmLabel: "Delete", danger: true }))) return;
  return api(`/transfers/${f.package_id}`, { method: "DELETE" }).then(refresh).catch(guard);
}

function runToggleWatermark(f: FileItem, refresh: () => void, guard: (err: unknown) => void) {
  const body = JSON.stringify({ watermark_enabled: f.watermark_enabled === false });
  return api(`/transfers/${f.package_id}`, { method: "PATCH", body }).then(refresh).catch(guard);
}

function runMoveItem(kind: "file" | "folder", id: string, target: string, refresh: () => void, guard: (err: unknown) => void) {
  const url = kind === "file" ? `/transfers/${id}` : `/folders/${id}`;
  const key = kind === "file" ? "folder_id" : "parent_id";
  return api(url, { method: "PATCH", body: JSON.stringify({ [key]: target }) }).then(refresh).catch(guard);
}

function useFileActions(folderId: string | null, refresh: () => void, guard: (err: unknown) => void) {
  return {
    newFolder: () => runCreateFolder(folderId, refresh, guard),
    renameFolder: (f: Folder) => runRenameFolder(f, refresh, guard),
    deleteFolder: (f: Folder) => runDeleteFolder(f, refresh, guard),
    renameFile: (f: FileItem) => runRenameFile(f, refresh, guard),
    deleteFile: (f: FileItem) => runDeleteFile(f, refresh, guard),
    toggleWatermark: (f: FileItem) => runToggleWatermark(f, refresh, guard),
    move: (kind: "file" | "folder", id: string, target: string) => runMoveItem(kind, id, target, refresh, guard),
  };
}

function DashboardCrumbs({ path, onOpen }: { path: Folder[]; onOpen: (id: string | null) => void }) {
  return (
    <nav className="crumbs" aria-label="Folder path">
      <button type="button" className="crumb" onClick={() => onOpen(null)}>
        My files
      </button>
      {path.map((f) => (
        <span key={f.folder_id} className="row" style={{ gap: 6 }}>
          <span className="muted">/</span>
          <button type="button" className="crumb" onClick={() => onOpen(f.folder_id)}>
            {f.name}
          </button>
        </span>
      ))}
    </nav>
  );
}

function DashboardHeaderActions({
  folderId,
  sharingFolder,
  onToggleShare,
  onNewFolder,
  onUploadFiles,
}: {
  folderId: string | null;
  sharingFolder: boolean;
  onToggleShare: () => void;
  onNewFolder: () => void;
  onUploadFiles: (files: FileList) => void;
}) {
  const fileInput = useRef<HTMLInputElement>(null);

  return (
    <>
      {folderId && (
        <button type="button" className="btn secondary small" onClick={onToggleShare}>
          {sharingFolder ? "Close sharing" : "Share this folder"}
        </button>
      )}
      <button type="button" className="btn secondary small" onClick={onNewFolder}>
        New folder
      </button>
      <button type="button" className="btn small" onClick={() => fileInput.current?.click()}>
        Upload
      </button>
      <input
        ref={fileInput}
        type="file"
        multiple
        hidden
        onChange={(e) => {
          if (e.target.files) onUploadFiles(e.target.files);
          e.target.value = "";
        }}
      />
    </>
  );
}

function EmptyFilesState({ dragging }: { dragging: boolean }) {
  return (
    <div className="empty">
      <p>
        <b>{dragging ? "Drop to upload" : "This folder is empty"}</b>
      </p>
      <p className="muted">
        Drag files here, or use Upload. Every file is encrypted on our servers with its own key.
      </p>
    </div>
  );
}

function LoadMoreBar({
  hasMore,
  loadingMore,
  loadedCount,
  onLoadMore,
}: {
  hasMore: boolean;
  loadingMore: boolean;
  loadedCount: number;
  onLoadMore: () => void;
}) {
  if (!hasMore) return null;
  return (
    <div style={{ padding: "16px", textAlign: "center", borderTop: "1px solid var(--color-border)" }}>
      <button type="button" className="btn secondary small" onClick={onLoadMore} disabled={loadingMore}>
        {loadingMore ? "Loading more files…" : `Load more files (${loadedCount} loaded)`}
      </button>
    </div>
  );
}

function FilesSection({
  folders,
  files,
  folderId,
  dragging,
  sharing,
  hasMore,
  loadingMore,
  onLoadMore,
  onOpen,
  onToggleShare,
  actions,
  onChanged,
  onError,
}: {
  folders: Folder[];
  files: FileItem[];
  folderId: string | null;
  dragging: boolean;
  sharing: string | null;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onOpen: (id: string | null) => void;
  onToggleShare: (id: string) => void;
  actions: ReturnType<typeof useFileActions>;
  onChanged: () => void;
  onError: (err: unknown) => void;
}) {
  const empty = folders.length === 0 && files.length === 0;

  return (
    <section className={`card files${dragging ? " dropping" : ""}`}>
      {empty ? (
        <EmptyFilesState dragging={dragging} />
      ) : (
        <ul className="file-list">
          {folders.map((f) => (
            <FolderRow
              key={f.folder_id}
              folder={f}
              folderId={folderId}
              sharing={sharing === f.folder_id}
              onOpen={onOpen}
              onToggleShare={() => onToggleShare(f.folder_id)}
              onMove={(t) => actions.move("folder", f.folder_id, t)}
              onRename={() => actions.renameFolder(f)}
              onDelete={() => actions.deleteFolder(f)}
              onChanged={onChanged}
              onError={onError}
            />
          ))}
          {files.map((f) => (
            <FileRow
              key={f.package_id}
              file={f}
              folderId={folderId}
              sharing={sharing === f.package_id}
              onShare={() => onToggleShare(f.package_id)}
              onToggleWatermark={() => actions.toggleWatermark(f)}
              onRename={() => actions.renameFile(f)}
              onDelete={() => actions.deleteFile(f)}
              onMove={(t) => actions.move("file", f.package_id, t)}
              onChanged={onChanged}
              onError={onError}
            />
          ))}
        </ul>
      )}
      <LoadMoreBar hasMore={hasMore} loadingMore={loadingMore} loadedCount={files.length} onLoadMore={onLoadMore} />
    </section>
  );
}

function FolderShareSlot({
  folderId,
  sharing,
  path,
  onClose,
  onChanged,
  onError,
}: {
  folderId: string | null;
  sharing: string | null;
  path: Folder[];
  onClose: () => void;
  onChanged: () => void;
  onError: (err: unknown) => void;
}) {
  if (!folderId || sharing !== folderId) return null;
  const current = path[path.length - 1];
  const folderName = current ? current.name : "this folder";
  return (
    <SharePanel
      target={{ kind: "folder", id: folderId, name: folderName }}
      title={folderName}
      onClose={onClose}
      onChanged={onChanged}
      onError={onError}
    />
  );
}

function DropMain({
  onDragChange,
  onDropFiles,
  children,
}: {
  onDragChange: (dragging: boolean) => void;
  onDropFiles: (files: FileList) => void;
  children: React.ReactNode;
}) {
  return (
    <main
      className="main"
      onDragOver={(e) => {
        e.preventDefault();
        onDragChange(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) onDragChange(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        onDragChange(false);
        if (e.dataTransfer.files.length) onDropFiles(e.dataTransfer.files);
      }}
    >
      <div className="main-inner">{children}</div>
    </main>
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

  const { uploads, uploadAll, dismissUpload } = useUploadManager({
    folderId,
    rightsOk,
    termsOk,
    refresh,
    guard,
  });

  const actions = useFileActions(folderId, refresh, guard);
  const open = (id: string | null) => router.push(id ? `/dashboard?folder=${id}` : "/dashboard");
  const toggleShare = (id: string) => setSharing(sharing === id ? null : id);

  if (email === null) return <DashboardSkeleton />;

  return (
    <DropMain onDragChange={setDragging} onDropFiles={uploadAll}>
      <PageHead
        eyebrow="Files"
        title="My files"
        actions={
          <DashboardHeaderActions
            folderId={folderId}
            sharingFolder={sharing === folderId}
            onToggleShare={() => toggleShare(folderId!)}
            onNewFolder={actions.newFolder}
            onUploadFiles={uploadAll}
          />
        }
      />

      <DashboardCrumbs path={path} onOpen={open} />
      <VerifyEmailBanner />
      <ConsentBanner
        rightsOk={rightsOk}
        termsOk={termsOk}
        onRightsChange={setRightsOk}
        onTermsChange={setTermsOk}
      />

      {error && <p className="error">{error}</p>}

      <FolderShareSlot
        folderId={folderId}
        sharing={sharing}
        path={path}
        onClose={() => setSharing(null)}
        onChanged={refresh}
        onError={guard}
      />

      <UploadsList uploads={uploads} onDismiss={dismissUpload} />

      <FilesSection
        folders={folders}
        files={files}
        folderId={folderId}
        dragging={dragging}
        sharing={sharing}
        hasMore={hasMore}
        loadingMore={loadingMore}
        onLoadMore={loadMore}
        onOpen={open}
        onToggleShare={toggleShare}
        actions={actions}
        onChanged={refresh}
        onError={guard}
      />

      <p className="small muted">
        Files are encrypted with keys only your signed-in session can open. Shared images are watermarked per
        recipient. <Link href="/">About</Link>
      </p>
    </DropMain>
  );
}
