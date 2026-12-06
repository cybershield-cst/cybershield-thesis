"use client";

import { useState } from "react";
import { ApiError, formatBytes, post } from "@/lib/api";
import type { Upload } from "./types";

// The API's limits (transfers/router.py PackageCreate), checked first so the user gets a
// plain sentence instead of "Input should be less than or equal to 104857600"
export const MAX_UPLOAD_BYTES = 100 * 1024 * 1024;
const MAX_NAME_LENGTH = 255;

export function refuseUpload(file: File): string | null {
  if (file.size === 0) return "This file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) return `Files can be up to ${formatBytes(MAX_UPLOAD_BYTES)}; this one is ${formatBytes(file.size)}.`;
  if (file.name.length > MAX_NAME_LENGTH) return `The file name is too long (over ${MAX_NAME_LENGTH} characters). Rename it and try again.`;
  return null;
}

// The session (1 h) is extended only by API calls, and the upload PUT goes straight to
// storage, so a long upload refreshes it, or /complete would answer 401 at the end
export const SESSION_REFRESH_MS = 10 * 60 * 1000;

export function keepSessionAlive(): () => void {
  const t = setInterval(() => {
    post("/auth/session/refresh").catch(() => undefined);
  }, SESSION_REFRESH_MS);
  return () => clearInterval(t);
}

export function useUploadManager({
  folderId,
  rightsOk,
  termsOk,
  refresh,
  guard,
}: {
  folderId: string | null;
  rightsOk: boolean;
  termsOk: boolean;
  refresh: () => void;
  guard: (err: unknown) => void;
}) {
  const [uploads, setUploads] = useState<Upload[]>([]);

  function patchUpload(id: string, change: Partial<Upload>) {
    setUploads((list) => list.map((u) => (u.id === id ? { ...u, ...change } : u)));
  }

  function dismissUpload(id: string) {
    setUploads((l) => l.filter((x) => x.id !== id));
  }

  async function uploadOne(file: File) {
    const id = crypto.randomUUID();
    const refused = refuseUpload(file);
    if (refused) {
      setUploads((list) => [...list, { id, name: file.name, progress: 0, state: "error", error: refused }]);
      return;
    }
    setUploads((list) => [...list, { id, name: file.name, progress: 0, state: "uploading" }]);
    const stopKeepAlive = keepSessionAlive();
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
        xhr.upload.onprogress = (e) =>
          e.lengthComputable && patchUpload(id, { progress: e.loaded / e.total });
        xhr.onload = () =>
          xhr.status < 300 ? resolve() : reject(new Error(`Storage rejected upload (${xhr.status})`));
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
    } finally {
      stopKeepAlive();
    }
  }

  function uploadAll(list: FileList | File[]) {
    // Sequential keeps server load and memory predictable for large batches
    Array.from(list).reduce((chain, f) => chain.then(() => uploadOne(f)), Promise.resolve());
  }

  return { uploads, uploadAll, dismissUpload };
}

