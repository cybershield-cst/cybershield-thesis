"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { FileItem, Folder } from "./types";

const PAGE_SIZE = 50;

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

function usePaginatedTransfers(folderId: string | null, guard: (err: unknown) => void) {
  const [files, setFiles] = useState<FileItem[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const folderParam = folderId ? `folder_id=${folderId}&` : "";

  const refreshFiles = useCallback(() => {
    const q = folderId ? `?folder_id=${folderId}` : "";
    api<FileItem[]>(`/transfers${q}`)
      .then((items) => {
        setFiles(items);
        setHasMore(items.length >= PAGE_SIZE);
      })
      .catch(guard);
  }, [folderId, guard]);

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    try {
      const more = await api<FileItem[]>(
        `/transfers?${folderParam}limit=${PAGE_SIZE}&offset=${files.length}`
      );
      setFiles((prev) => {
        const existingIds = new Set(prev.map((f) => f.package_id));
        const uniqueMore = more.filter((f) => !existingIds.has(f.package_id));
        return [...prev, ...uniqueMore];
      });
      setHasMore(more.length >= PAGE_SIZE);
    } catch (err) {
      guard(err);
    } finally {
      setLoadingMore(false);
    }
  }, [files.length, folderParam, guard, hasMore, loadingMore]);

  return { files, hasMore, loadingMore, loadMore, refreshFiles };
}

export function useDashboardData(folderId: string | null) {
  const router = useRouter();
  const [email, setEmail] = useState<string | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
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

  const { files, hasMore, loadingMore, loadMore, refreshFiles } = usePaginatedTransfers(
    folderId,
    guard,
  );

  const refresh = useCallback(() => {
    api<Folder[]>(`/folders${folderId ? `?parent_id=${folderId}` : ""}`)
      .then(setFolders)
      .catch(guard);
    refreshFiles();
  }, [folderId, guard, refreshFiles]);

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

  return { email, folders, files, hasMore, loadingMore, loadMore, path, error, setError, refresh, guard };
}
