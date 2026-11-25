export interface TimelinePoint {
  date: string;
  label: string;
  files: number;
  bytes: number;
  shares: number;
}

export interface MetricsData {
  users: {
    total?: number;
    active?: number;
    deactivated?: number;
    admins?: number;
    new_today?: number;
    new_7d?: number;
  };
  storage: {
    total_files?: number;
    total_bytes?: number;
    ready_files?: number;
    processing_files?: number;
    watermarked_files?: number;
  };
  sharing: {
    total_shares?: number;
    active_shares?: number;
    inactive_shares?: number;
    total_downloads?: number;
  };
  forensics: {
    total_watermarks?: number;
    total_traces?: number;
    leaks_identified?: number;
  };
  timeline?: TimelinePoint[];
  timestamp?: string;
}

export interface AdminUser {
  user_id: string;
  email: string;
  display_name: string | null;
  is_admin: boolean;
  is_active: boolean;
  suspended_by_admin?: boolean;
  created_at: string | null;
  files_count: number;
  total_bytes: number;
  shares_count: number;
}

export interface SystemHealth {
  status: string;
  database: { status: string; latency_ms: number };
  storage: { status: string; latency_ms: number };
  queue?: {
    status: string;
    latency_ms: number;
    pending_jobs: number;
    queues: {
      ingest: number;
      delivery: number;
      prepare: number;
      forensics: number;
      total_pending: number;
    };
  };
  timestamp: string;
}

/** Counts with the viewer's digit grouping (5180 → "5,180" in en). */
export function formatCount(n: number = 0): string {
  return n.toLocaleString();
}

export function formatBytes(bytes: number = 0): string {
  if (bytes === 0) return "0 B";
  const k = 1024;
  const sizes = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
}

export function formatDate(isoString: string | null): string {
  if (!isoString) return "-";
  return new Date(isoString).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}
