"use client";

import { useState } from "react";
import { ApiError, post } from "@/lib/api";
import type { Upload } from "./types";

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
    }
  }

  function uploadAll(list: FileList | File[]) {
    // Sequential keeps server load and memory predictable for large batches
    Array.from(list).reduce((chain, f) => chain.then(() => uploadOne(f)), Promise.resolve());
  }

  return { uploads, uploadAll, dismissUpload };
}

