"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { api, post } from "@/lib/api";

// --- Minimalist Wireframe / Skeleton SVG Icons (No colored fills) ---
function UsersSkeletonIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
    </svg>
  );
}

function StorageSkeletonIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <ellipse cx="12" cy="5" rx="9" ry="3" />
      <path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3" />
      <path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" />
    </svg>
  );
}

function SharesSkeletonIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="18" cy="5" r="3" />
      <circle cx="6" cy="12" r="3" />
      <circle cx="18" cy="19" r="3" />
      <line x1="8.59" y1="13.51" x2="15.42" y2="17.49" />
      <line x1="15.41" y1="6.51" x2="8.59" y2="10.49" />
    </svg>
  );
}

function ShieldSkeletonIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
      <path d="m9 12 2 2 4-4" />
    </svg>
  );
}

function LockSkeletonIcon() {
  return (
    <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
      <path d="M7 11V7a5 5 0 0 1 10 0v4" />
    </svg>
  );
}

function RefreshSkeletonIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-1.19" />
    </svg>
  );
}

interface TimelinePoint {
  date: string;
  label: string;
  files: number;
  bytes: number;
  shares: number;
}

interface MetricsData {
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

interface AdminUser {
  user_id: string;
  email: string;
  display_name: string | null;
  is_admin: boolean;
  is_active: boolean;
  created_at: string | null;
  files_count: number;
  total_bytes: number;
  shares_count: number;
}

interface SystemHealth {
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

function formatBytes(bytes: number = 0): string {
  if (bytes === 0) return "0 B";
  const k = 1024;
  const sizes = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
}

function formatDate(isoString: string | null): string {
  if (!isoString) return "-";
  return new Date(isoString).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

// Minimalist wireframe tooltip
function CustomTooltip({ active, payload, label }: any) {
  if (active && payload && payload.length) {
    const data = payload[0].payload;
    return (
      <div
        style={{
          background: "var(--surface)",
          border: "1px solid var(--border)",
          padding: "8px 12px",
          borderRadius: "6px",
          fontSize: "0.8rem",
          color: "var(--fg)",
        }}
      >
        <div style={{ fontWeight: 600, marginBottom: "4px", color: "var(--dim)" }}>{label} ({data.date})</div>
        <div>Storage: <strong>{formatBytes(data.bytes)}</strong></div>
        <div>Packages: <strong>{data.files}</strong></div>
        <div>Shares: <strong>{data.shares}</strong></div>
      </div>
    );
  }
  return null;
}

export default function AdminDashboardPage() {
  const [loading, setLoading] = useState(true);
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null);
  const [currentUserId, setCurrentUserId] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<MetricsData | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [search, setSearch] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [activeChartMetric, setActiveChartMetric] = useState<"bytes" | "files" | "shares">("bytes");
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionLoadingId, setActionLoadingId] = useState<string | null>(null);

  async function loadData() {
    setRefreshing(true);
    setActionError(null);

    let me: { user_id: string; email: string; is_admin: boolean } | null = null;
    try {
      me = await api<{ user_id: string; email: string; is_admin: boolean }>("/auth/me");
    } catch {
      setIsAdmin(false);
      setLoading(false);
      setRefreshing(false);
      return;
    }

    if (!me?.is_admin) {
      setIsAdmin(false);
      setLoading(false);
      setRefreshing(false);
      return;
    }

    setIsAdmin(true);
    setCurrentUserId(me.user_id);

    try {
      const [m, u, h] = await Promise.all([
        api<MetricsData>("/admin/metrics"),
        api<AdminUser[]>("/admin/users"),
        api<SystemHealth>("/admin/system"),
      ]);

      setMetrics(m);
      setUsers(u);
      setHealth(h);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to load admin dashboard data.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  useEffect(() => {
    loadData();
  }, []);

  async function handleToggleRole(userId: string, targetAdmin: boolean) {
    setActionLoadingId(userId);
    setActionError(null);
    try {
      await post(`/admin/users/${userId}/role`, { is_admin: targetAdmin });
      setUsers((prev) =>
        prev.map((u) => (u.user_id === userId ? { ...u, is_admin: targetAdmin } : u))
      );
      if (metrics) {
        setMetrics({
          ...metrics,
          users: {
            ...metrics.users,
            admins: (metrics.users.admins ?? 0) + (targetAdmin ? 1 : -1),
          },
        });
      }
    } catch (err: any) {
      setActionError(err.message || "Failed to update user role.");
    } finally {
      setActionLoadingId(null);
    }
  }

  async function handleToggleStatus(userId: string, targetActive: boolean) {
    setActionLoadingId(userId);
    setActionError(null);
    try {
      await post(`/admin/users/${userId}/status`, { is_active: targetActive });
      setUsers((prev) =>
        prev.map((u) => (u.user_id === userId ? { ...u, is_active: targetActive } : u))
      );
      if (metrics) {
        setMetrics({
          ...metrics,
          users: {
            ...metrics.users,
            active: (metrics.users.active ?? 0) + (targetActive ? 1 : -1),
            deactivated: (metrics.users.deactivated ?? 0) + (targetActive ? -1 : 1),
          },
        });
      }
    } catch (err: any) {
      setActionError(err.message || "Failed to update user account status.");
    } finally {
      setActionLoadingId(null);
    }
  }

  if (loading) {
    return (
      <div className="panel" style={{ maxWidth: "800px", margin: "40px auto", textAlign: "center" }}>
        <p className="dim">Verifying administrator credentials...</p>
      </div>
    );
  }

  if (isAdmin === false) {
    return (
      <div className="panel" style={{ maxWidth: "560px", margin: "60px auto", textAlign: "center" }}>
        <div style={{ display: "inline-flex", justifyContent: "center", marginBottom: "14px", color: "var(--dim)" }}>
          <LockSkeletonIcon />
        </div>
        <h2 style={{ marginBottom: "8px" }}>Access Restricted</h2>
        <p className="dim" style={{ marginBottom: "24px" }}>
          This control plane requires administrator privileges.
        </p>
        <Link href="/dashboard" className="btn btn-primary">
          Return to My Files
        </Link>
      </div>
    );
  }

  const filteredUsers = users.filter(
    (u) =>
      u.email.toLowerCase().includes(search.toLowerCase()) ||
      (u.display_name && u.display_name.toLowerCase().includes(search.toLowerCase()))
  );

  const chartData = (metrics?.timeline ?? []).map((pt) => ({
    ...pt,
    megabytes: Math.round((pt.bytes / (1024 * 1024)) * 100) / 100,
  }));

  return (
    <div style={{ maxWidth: "1200px", margin: "0 auto", padding: "16px 8px 60px" }}>
      {/* Top Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", flexWrap: "wrap", gap: "16px", marginBottom: "24px" }}>
        <div>
          <span className="eyebrow">Platform Control Center</span>
          <h1 style={{ margin: "4px 0 0", fontSize: "1.75rem", fontWeight: "600", letterSpacing: "-0.02em" }}>Admin Dashboard</h1>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          {health && (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "8px",
                padding: "6px 12px",
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: "6px",
                fontSize: "0.82rem",
              }}
            >
              <span
                style={{
                  width: "6px",
                  height: "6px",
                  borderRadius: "50%",
                  background: health.status === "healthy" ? "#10b981" : "var(--dim)",
                }}
              />
              <span style={{ color: "var(--fg)" }}>
                {health.status === "healthy" ? "Operational" : "Degraded"}
              </span>
            </div>
          )}
          <button
            onClick={loadData}
            disabled={refreshing}
            className="btn btn-secondary"
            style={{ fontSize: "0.82rem", padding: "6px 12px", display: "inline-flex", alignItems: "center", gap: "6px" }}
          >
            <RefreshSkeletonIcon />
            <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </div>

      {actionError && (
        <div
          style={{
            padding: "10px 14px",
            marginBottom: "20px",
            background: "transparent",
            border: "1px solid rgba(239, 68, 68, 0.4)",
            borderRadius: "6px",
            color: "#f87171",
            fontSize: "0.85rem",
          }}
        >
          {actionError}
        </div>
      )}

      {/* KPI Wireframe / Skeleton Cards */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
          gap: "16px",
          marginBottom: "20px",
        }}
      >
        {/* Card 1: Users */}
        <div className="panel" style={{ padding: "20px", margin: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Users</span>
            <span style={{ color: "var(--dim)" }}><UsersSkeletonIcon /></span>
          </div>
          <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
            {metrics?.users.total ?? 0}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <span>{metrics?.users.active ?? 0} active</span> •{" "}
            <span>{metrics?.users.deactivated ?? 0} deactivated</span> •{" "}
            <span>+{metrics?.users.new_7d ?? 0} this week</span>
          </div>
        </div>

        {/* Card 2: Files & Storage */}
        <div className="panel" style={{ padding: "20px", margin: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Vault Storage</span>
            <span style={{ color: "var(--dim)" }}><StorageSkeletonIcon /></span>
          </div>
          <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
            {formatBytes(metrics?.storage.total_bytes)}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <span>{metrics?.storage.total_files ?? 0} packages</span> •{" "}
            <span>{metrics?.storage.ready_files ?? 0} ready</span> •{" "}
            <span>{metrics?.storage.watermarked_files ?? 0} watermarked</span>
          </div>
        </div>

        {/* Card 3: Shares & Delivery */}
        <div className="panel" style={{ padding: "20px", margin: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Deliveries & Shares</span>
            <span style={{ color: "var(--dim)" }}><SharesSkeletonIcon /></span>
          </div>
          <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
            {metrics?.sharing.total_downloads ?? 0}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <span>{metrics?.sharing.active_shares ?? 0} active links</span> •{" "}
            <span>{metrics?.sharing.total_shares ?? 0} transfers</span>
          </div>
        </div>

        {/* Card 4: Forensic Security */}
        <div className="panel" style={{ padding: "20px", margin: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Forensics & Tracing</span>
            <span style={{ color: "var(--dim)" }}><ShieldSkeletonIcon /></span>
          </div>
          <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
            {metrics?.forensics.total_watermarks ?? 0}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <span>Watermarks embedded</span> •{" "}
            <span>{metrics?.forensics.total_traces ?? 0} leak traces</span>
          </div>
        </div>
      </div>

      {/* Wireframe Infrastructure & Queue Health */}
      {health && (
        <div className="panel" style={{ padding: "16px 20px", margin: "0 0 20px 0" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "16px", marginBottom: "12px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Infrastructure Status</span>
            <div style={{ display: "flex", gap: "20px", flexWrap: "wrap", fontSize: "0.82rem", color: "var(--dim)" }}>
              <div>
                <span>Database: </span>
                <span style={{ color: "var(--fg)", fontWeight: 500 }}>PostgreSQL</span> ({health.database.latency_ms}ms)
              </div>
              <div>
                <span>Object Storage: </span>
                <span style={{ color: "var(--fg)", fontWeight: 500 }}>
                  MinIO / RustFS
                </span> ({health.storage.latency_ms}ms)
              </div>
              <div>
                <span>Message Broker: </span>
                <span style={{ color: "var(--fg)", fontWeight: 500 }}>
                  RabbitMQ
                </span> ({health.queue?.latency_ms ?? 0}ms)
              </div>
            </div>
          </div>

          {/* Skeleton Queue Badges */}
          {health.queue && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: "8px",
                paddingTop: "12px",
                borderTop: "1px solid var(--border)",
                fontSize: "0.78rem",
              }}
            >
              <span className="dim">Queue Depth:</span>
              <span style={{ padding: "2px 8px", borderRadius: "4px", border: "1px solid var(--border)", color: "var(--dim)" }}>
                cst.ingest: <strong style={{ color: "var(--fg)" }}>{health.queue.queues.ingest}</strong>
              </span>
              <span style={{ padding: "2px 8px", borderRadius: "4px", border: "1px solid var(--border)", color: "var(--dim)" }}>
                cst.prepare: <strong style={{ color: "var(--fg)" }}>{health.queue.queues.prepare}</strong>
              </span>
              <span style={{ padding: "2px 8px", borderRadius: "4px", border: "1px solid var(--border)", color: "var(--dim)" }}>
                cst.delivery: <strong style={{ color: "var(--fg)" }}>{health.queue.queues.delivery}</strong>
              </span>
              <span style={{ padding: "2px 8px", borderRadius: "4px", border: "1px solid var(--border)", color: "var(--dim)" }}>
                cst.forensics: <strong style={{ color: "var(--fg)" }}>{health.queue.queues.forensics}</strong>
              </span>
              <span className="dim" style={{ marginLeft: "auto" }}>
                Total in flight: <strong style={{ color: "var(--fg)" }}>{health.queue.pending_jobs}</strong>
              </span>
            </div>
          )}
        </div>
      )}

      {/* Wireframe Timeline Chart */}
      <div className="panel" style={{ padding: "20px", margin: "0 0 20px 0" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px", marginBottom: "16px" }}>
          <div>
            <h3 style={{ margin: 0, fontSize: "1.1rem", fontWeight: 600 }}>Activity Timeline</h3>
            <p className="dim" style={{ margin: "2px 0 0", fontSize: "0.8rem" }}>
              7-day trend
            </p>
          </div>
          {/* Wireframe switcher buttons */}
          <div style={{ display: "flex", gap: "4px", background: "var(--surface)", padding: "3px", borderRadius: "6px", border: "1px solid var(--border)" }}>
            <button
              type="button"
              onClick={() => setActiveChartMetric("bytes")}
              style={{
                fontSize: "0.75rem",
                padding: "4px 10px",
                borderRadius: "4px",
                border: activeChartMetric === "bytes" ? "1px solid var(--border)" : "none",
                background: activeChartMetric === "bytes" ? "var(--bg)" : "transparent",
                color: activeChartMetric === "bytes" ? "var(--fg)" : "var(--dim)",
                cursor: "pointer",
              }}
            >
              Storage (MB)
            </button>
            <button
              type="button"
              onClick={() => setActiveChartMetric("files")}
              style={{
                fontSize: "0.75rem",
                padding: "4px 10px",
                borderRadius: "4px",
                border: activeChartMetric === "files" ? "1px solid var(--border)" : "none",
                background: activeChartMetric === "files" ? "var(--bg)" : "transparent",
                color: activeChartMetric === "files" ? "var(--fg)" : "var(--dim)",
                cursor: "pointer",
              }}
            >
              Packages
            </button>
            <button
              type="button"
              onClick={() => setActiveChartMetric("shares")}
              style={{
                fontSize: "0.75rem",
                padding: "4px 10px",
                borderRadius: "4px",
                border: activeChartMetric === "shares" ? "1px solid var(--border)" : "none",
                background: activeChartMetric === "shares" ? "var(--bg)" : "transparent",
                color: activeChartMetric === "shares" ? "var(--fg)" : "var(--dim)",
                cursor: "pointer",
              }}
            >
              Shares
            </button>
          </div>
        </div>

        {chartData.length === 0 ? (
          <div style={{ padding: "40px", textAlign: "center", color: "var(--dim)" }}>
            No activity history available for the last 7 days.
          </div>
        ) : (
          <div style={{ width: "100%", height: 220 }}>
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                <defs>
                  <linearGradient id="skeletonFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#94a3b8" stopOpacity={0.18} />
                    <stop offset="95%" stopColor="#94a3b8" stopOpacity={0.0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                <XAxis dataKey="label" stroke="var(--dim)" fontSize={11} tickLine={false} />
                <YAxis stroke="var(--dim)" fontSize={11} tickLine={false} />
                <Tooltip content={<CustomTooltip />} />
                {activeChartMetric === "bytes" && (
                  <Area
                    type="monotone"
                    dataKey="megabytes"
                    stroke="#cbd5e1"
                    strokeWidth={1.5}
                    fillOpacity={1}
                    fill="url(#skeletonFill)"
                    name="Storage (MB)"
                  />
                )}
                {activeChartMetric === "files" && (
                  <Area
                    type="monotone"
                    dataKey="files"
                    stroke="#cbd5e1"
                    strokeWidth={1.5}
                    fillOpacity={1}
                    fill="url(#skeletonFill)"
                    name="Packages"
                  />
                )}
                {activeChartMetric === "shares" && (
                  <Area
                    type="monotone"
                    dataKey="shares"
                    stroke="#cbd5e1"
                    strokeWidth={1.5}
                    fillOpacity={1}
                    fill="url(#skeletonFill)"
                    name="Shares"
                  />
                )}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* User Directory Table Section */}
      <div className="panel" style={{ padding: "20px", margin: 0 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: "12px",
            marginBottom: "16px",
          }}
        >
          <div>
            <h3 style={{ margin: 0, fontSize: "1.15rem", fontWeight: 600 }}>User Directory</h3>
            <p className="dim" style={{ margin: "2px 0 0", fontSize: "0.8rem" }}>
              {users.length} registered accounts
            </p>
          </div>
          <input
            type="text"
            placeholder="Search email..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{
              padding: "6px 12px",
              borderRadius: "5px",
              border: "1px solid var(--border)",
              background: "var(--bg)",
              color: "inherit",
              maxWidth: "260px",
              fontSize: "0.85rem",
            }}
          />
        </div>

        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left", color: "var(--dim)" }}>
                <th style={{ padding: "8px 10px" }}>User</th>
                <th style={{ padding: "8px 10px" }}>Role</th>
                <th style={{ padding: "8px 10px" }}>Status</th>
                <th style={{ padding: "8px 10px" }}>Files</th>
                <th style={{ padding: "8px 10px" }}>Storage</th>
                <th style={{ padding: "8px 10px" }}>Shares</th>
                <th style={{ padding: "8px 10px" }}>Created</th>
                <th style={{ padding: "8px 10px", textAlign: "right" }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredUsers.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ padding: "24px", textAlign: "center", color: "var(--dim)" }}>
                    No users matching &quot;{search}&quot;
                  </td>
                </tr>
              ) : (
                filteredUsers.map((u) => {
                  const isSelf = u.user_id === currentUserId;
                  const isBusy = actionLoadingId === u.user_id;

                  return (
                    <tr key={u.user_id} style={{ borderBottom: "1px solid var(--border)" }}>
                      <td style={{ padding: "10px" }}>
                        <div style={{ fontWeight: 500 }}>
                          {u.email}
                          {isSelf && (
                            <span
                              style={{
                                marginLeft: "6px",
                                fontSize: "0.7rem",
                                color: "var(--dim)",
                                border: "1px solid var(--border)",
                                padding: "1px 5px",
                                borderRadius: "3px",
                              }}
                            >
                              You
                            </span>
                          )}
                        </div>
                        {u.display_name && (
                          <div style={{ fontSize: "0.75rem", color: "var(--dim)" }}>{u.display_name}</div>
                        )}
                      </td>
                      <td style={{ padding: "10px" }}>
                        {u.is_admin ? (
                          <span
                            style={{
                              padding: "2px 6px",
                              borderRadius: "4px",
                              fontSize: "0.72rem",
                              fontWeight: 500,
                              border: "1px solid var(--border)",
                              color: "var(--fg)",
                            }}
                          >
                            Admin
                          </span>
                        ) : (
                          <span style={{ color: "var(--dim)", fontSize: "0.8rem" }}>User</span>
                        )}
                      </td>
                      <td style={{ padding: "10px" }}>
                        <span
                          style={{
                            padding: "2px 6px",
                            borderRadius: "4px",
                            fontSize: "0.72rem",
                            border: u.is_active ? "1px solid rgba(16, 185, 129, 0.3)" : "1px solid rgba(239, 68, 68, 0.3)",
                            color: u.is_active ? "#10b981" : "#f87171",
                          }}
                        >
                          {u.is_active ? "Active" : "Suspended"}
                        </span>
                      </td>
                      <td style={{ padding: "10px" }}>{u.files_count}</td>
                      <td style={{ padding: "10px" }}>{formatBytes(u.total_bytes)}</td>
                      <td style={{ padding: "10px" }}>{u.shares_count}</td>
                      <td style={{ padding: "10px", color: "var(--dim)" }}>{formatDate(u.created_at)}</td>
                      <td style={{ padding: "10px", textAlign: "right" }}>
                        <div style={{ display: "inline-flex", gap: "6px" }}>
                          {/* Toggle Admin Role */}
                          <button
                            type="button"
                            disabled={isSelf || isBusy}
                            onClick={() => handleToggleRole(u.user_id, !u.is_admin)}
                            title={isSelf ? "Cannot demote your own account" : u.is_admin ? "Demote to standard user" : "Promote to administrator"}
                            style={{
                              fontSize: "0.74rem",
                              padding: "3px 8px",
                              borderRadius: "4px",
                              border: "1px solid var(--border)",
                              background: "transparent",
                              color: "var(--fg)",
                              cursor: isSelf || isBusy ? "not-allowed" : "pointer",
                              opacity: isSelf ? 0.4 : 1,
                            }}
                          >
                            {u.is_admin ? "Demote" : "Promote"}
                          </button>

                          {/* Toggle Active / Suspended */}
                          <button
                            type="button"
                            disabled={isSelf || isBusy}
                            onClick={() => handleToggleStatus(u.user_id, !u.is_active)}
                            title={isSelf ? "Cannot suspend your own account" : u.is_active ? "Suspend account" : "Reactivate account"}
                            style={{
                              fontSize: "0.74rem",
                              padding: "3px 8px",
                              borderRadius: "4px",
                              border: "1px solid var(--border)",
                              background: "transparent",
                              color: u.is_active ? "#f87171" : "#10b981",
                              cursor: isSelf || isBusy ? "not-allowed" : "pointer",
                              opacity: isSelf ? 0.4 : 1,
                            }}
                          >
                            {u.is_active ? "Suspend" : "Reactivate"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
