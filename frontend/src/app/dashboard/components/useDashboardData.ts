"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { loginPath } from "@/lib/next";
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

// Poll while files are processing: every 2 s at first, slowing to 30 s for long jobs,
// and not at all while the tab is hidden (it catches up when shown again)
export const POLL_FIRST_MS = 2000;
export const POLL_MAX_MS = 30000;

export function pollDelay(round: number): number {
  return Math.min(POLL_FIRST_MS * 1.5 ** round, POLL_MAX_MS);
}

function useProcessingPolling(files: FileItem[], refresh: () => void) {
  const processing = files.some((f) => f.status === "PROCESSING");
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;
  useEffect(() => {
    if (!processing) return;
    let round = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const schedule = () => {
      clearTimeout(timer);
      if (document.hidden) return;
      timer = setTimeout(() => {
        refreshRef.current();
        round += 1;
        schedule();
      }, pollDelay(round));
    };
    const onVisible = () => {
      if (document.hidden) return clearTimeout(timer);
      round = 0;
      refreshRef.current();
      schedule();
    };
    schedule();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [processing]);
}

function buildTransfersUrl(folderId: string | null, limit?: number, offset?: number): string {
  const params = new URLSearchParams();
  if (folderId) params.set("folder_id", folderId);
  if (offset !== undefined && offset > 0) {
    params.set("limit", String(limit ?? PAGE_SIZE));
    params.set("offset", String(offset));
  } else if (limit !== undefined && limit > PAGE_SIZE) {
    params.set("limit", String(limit));
    params.set("offset", "0");
  }
  const q = params.toString();
  return `/transfers${q ? `?${q}` : ""}`;
}

function mergeUniqueFiles(prev: FileItem[], more: FileItem[]): FileItem[] {
  const existingIds = new Set(prev.map((f) => f.package_id));
  return [...prev, ...more.filter((f) => !existingIds.has(f.package_id))];
}

function isLatestRequest(
  activeFolderRef: React.MutableRefObject<string | null>,
  requestedFolder: string | null,
  seqRef: React.MutableRefObject<number>,
  reqSeq: number,
): boolean {
  return activeFolderRef.current === requestedFolder && seqRef.current === reqSeq;
}

interface LoadMoreContext {
  folderId: string | null;
  serverOffsetRef: React.MutableRefObject<number>;
  activeFolderRef: React.MutableRefObject<string | null>;
  loadSeqRef: React.MutableRefObject<number>;
  refreshSeqRef: React.MutableRefObject<number>;
  setFiles: React.Dispatch<React.SetStateAction<FileItem[]>>;
  hasMore: boolean;
  setHasMore: React.Dispatch<React.SetStateAction<boolean>>;
  guard: (err: unknown) => void;
}

function useLoadMoreTransfers(ctx: LoadMoreContext) {
  const [loadingMore, setLoadingMore] = useState(false);
  const {
    folderId,
    serverOffsetRef,
    activeFolderRef,
    loadSeqRef,
    refreshSeqRef,
    setFiles,
    hasMore,
    setHasMore,
    guard,
  } = ctx;

  useEffect(() => {
    loadSeqRef.current++;
    setLoadingMore(false);
  }, [folderId, loadSeqRef]);

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    const requestedFolder = folderId;
    const reqSeq = ++loadSeqRef.current;
    const url = buildTransfersUrl(requestedFolder, PAGE_SIZE, serverOffsetRef.current);

    try {
      const more = await api<FileItem[]>(url);
      if (!isLatestRequest(activeFolderRef, requestedFolder, loadSeqRef, reqSeq)) return;

      refreshSeqRef.current++;
      serverOffsetRef.current += more.length;
      setFiles((prev) => mergeUniqueFiles(prev, more));
      setHasMore(more.length >= PAGE_SIZE);
    } catch (err) {
      if (isLatestRequest(activeFolderRef, requestedFolder, loadSeqRef, reqSeq)) guard(err);
    } finally {
      if (loadSeqRef.current === reqSeq) setLoadingMore(false);
    }
  }, [activeFolderRef, folderId, guard, hasMore, loadSeqRef, loadingMore, refreshSeqRef, serverOffsetRef, setFiles, setHasMore]);

  return { loadingMore, loadMore };
}

function usePaginatedTransfers(folderId: string | null, guard: (err: unknown) => void) {
  const [files, setFiles] = useState<FileItem[]>([]);
  const [hasMore, setHasMore] = useState(false);

  const activeFolderRef = useRef(folderId);
  activeFolderRef.current = folderId;

  const serverOffsetRef = useRef(PAGE_SIZE);
  const lastFolderIdRef = useRef(folderId);
  const loadSeqRef = useRef(0);
  const refreshSeqRef = useRef(0);

  if (lastFolderIdRef.current !== folderId) {
    lastFolderIdRef.current = folderId;
    serverOffsetRef.current = PAGE_SIZE;
    loadSeqRef.current++;
    refreshSeqRef.current++;
  }

  const { loadingMore, loadMore } = useLoadMoreTransfers({
    folderId,
    serverOffsetRef,
    activeFolderRef,
    loadSeqRef,
    refreshSeqRef,
    setFiles,
    hasMore,
    setHasMore,
    guard,
  });

  const refreshFiles = useCallback(() => {
    const requestedFolder = folderId;
    const reqSeq = ++refreshSeqRef.current;
    const countToFetch = Math.min(500, Math.max(PAGE_SIZE, serverOffsetRef.current));
    const url = buildTransfersUrl(requestedFolder, countToFetch, 0);

    api<FileItem[]>(url)
      .then((items) => {
        if (!isLatestRequest(activeFolderRef, requestedFolder, refreshSeqRef, reqSeq)) return;
        setFiles(items);
        serverOffsetRef.current = items.length;
        setHasMore(items.length >= countToFetch);
      })
      .catch((err) => {
        if (isLatestRequest(activeFolderRef, requestedFolder, refreshSeqRef, reqSeq)) guard(err);
      });
  }, [activeFolderRef, folderId, guard, refreshSeqRef]);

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
        router.push(loginPath());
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
