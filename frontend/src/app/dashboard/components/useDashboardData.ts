"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { FileItem, Folder } from "./types";

function useFolderNavigation(
  folderId: string | null,
  guard: (err: unknown) => void,
) {
  const [path, setPath] = useState<Folder[]>([]);
  useEffect(() => {
    if (folderId) {
      api<Folder[]>(`/folders/${folderId}/path`).then(setPath).catch(guard);
    } else {
      setPath([]);
    }
  }, [folderId, guard]);
  return path;
}

function useProcessingPolling(files: FileItem[], refresh: () => void) {
  useEffect(() => {
    if (!files.some((f) => f.status === "PROCESSING")) return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [files, refresh]);
}

export function useDashboardData(folderId: string | null) {
  const router = useRouter();
  const [email, setEmail] = useState<string | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [files, setFiles] = useState<FileItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  const guard = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) {
        router.push("/login");
      } else {
        setError((err as Error).message);
      }
    },
    [router],
  );

  const q = folderId ? `?folder_id=${folderId}` : "";
  const refresh = useCallback(() => {
    api<Folder[]>(`/folders${folderId ? `?parent_id=${folderId}` : ""}`)
      .then(setFolders)
      .catch(guard);
    api<FileItem[]>(`/transfers${q}`)
      .then(setFiles)
      .catch(guard);
  }, [folderId, q, guard]);

  useEffect(() => {
    api<{ email: string }>("/auth/me")
      .then((me) => setEmail(me.email))
      .catch(guard);
  }, [guard]);

  useEffect(() => {
    setError(null);
    refresh();
  }, [folderId, refresh]);

  const path = useFolderNavigation(folderId, guard);
  useProcessingPolling(files, refresh);

  return { email, folders, files, path, error, setError, refresh, guard };
}
