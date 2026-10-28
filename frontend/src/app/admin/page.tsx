"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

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

export default function AdminDashboardPage() {
  const [loading, setLoading] = useState(true);
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null);
  const [metrics, setMetrics] = useState<MetricsData | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [search, setSearch] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  async function loadData() {
    setRefreshing(true);
    try {
      const me = await api<{ user_id: string; email: string; is_admin: boolean }>("/auth/me");
      if (!me?.is_admin) {
        setIsAdmin(false);
        setLoading(false);
        setRefreshing(false);
        return;
      }
      setIsAdmin(true);

      const [m, u, h] = await Promise.all([
        api<MetricsData>("/admin/metrics"),
        api<AdminUser[]>("/admin/users"),
        api<SystemHealth>("/admin/system"),
      ]);

      setMetrics(m);
      setUsers(u);
      setHealth(h);
    } catch {
      setIsAdmin(false);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  useEffect(() => {
    loadData();
  }, []);

  if (loading) {
    return (
      <div className="panel" style={{ maxWidth: "800px", margin: "40px auto", textAlign: "center" }}>
        <p className="dim">Verifying administrator privileges...</p>
      </div>
    );
  }

  if (isAdmin === false) {
    return (
      <div className="panel" style={{ maxWidth: "560px", margin: "60px auto", textAlign: "center" }}>
        <div style={{ fontSize: "2.5rem", marginBottom: "12px" }}>🔒</div>
        <h2 style={{ marginBottom: "8px" }}>Access Restricted</h2>
        <p className="dim" style={{ marginBottom: "24px" }}>
          This control plane requires administrative privileges. If you are an operator, please log in with an administrator account.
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

  return (
    <div style={{ maxWidth: "1200px", margin: "0 auto", padding: "16px 8px 60px" }}>
      {/* Top Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", flexWrap: "wrap", gap: "16px", marginBottom: "28px" }}>
        <div>
          <span className="eyebrow">Platform Control Center</span>
          <h1 style={{ margin: "4px 0 0", fontSize: "1.85rem", fontWeight: "700" }}>Admin Dashboard</h1>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          {health && (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "8px",
                padding: "6px 12px",
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: "20px",
                fontSize: "0.85rem",
              }}
            >
              <span
                style={{
                  width: "8px",
                  height: "8px",
                  borderRadius: "50%",
                  background: health.status === "healthy" ? "#10b981" : "#f59e0b",
                  boxShadow: health.status === "healthy" ? "0 0 8px #10b981" : "none",
                }}
              />
              <span style={{ fontWeight: 500 }}>
                {health.status === "healthy" ? "All Systems Operational" : "Degraded Performance"}
              </span>
            </div>
          )}
          <button
            onClick={loadData}
            disabled={refreshing}
            className="btn btn-secondary"
            style={{ fontSize: "0.85rem", padding: "6px 14px" }}
          >
            {refreshing ? "Refreshing..." : "↻ Refresh Metrics"}
          </button>
        </div>
      </div>

      {/* KPI Cards Grid */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
          gap: "16px",
          marginBottom: "32px",
        }}
      >
        {/* Card 1: Users */}
        <div className="panel" style={{ padding: "20px", margin: 0, borderTop: "3px solid var(--blue)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Registered Users</span>
            <span style={{ fontSize: "1.3rem" }}>👥</span>
          </div>
          <div style={{ fontSize: "2rem", fontWeight: "700", marginBottom: "8px" }}>
            {metrics?.users.total ?? 0}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <span style={{ color: "#10b981", fontWeight: "600" }}>{metrics?.users.active ?? 0}</span> active •{" "}
            <span>{metrics?.users.deactivated ?? 0}</span> deactivated •{" "}
            <span style={{ color: "var(--blue)" }}>+{metrics?.users.new_7d ?? 0}</span> this week
          </div>
        </div>

        {/* Card 2: Files & Storage */}
        <div className="panel" style={{ padding: "20px", margin: 0, borderTop: "3px solid #8b5cf6" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Total Vault Storage</span>
            <span style={{ fontSize: "1.3rem" }}>💾</span>
          </div>
          <div style={{ fontSize: "2rem", fontWeight: "700", marginBottom: "8px" }}>
            {formatBytes(metrics?.storage.total_bytes)}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <strong>{metrics?.storage.total_files ?? 0}</strong> packages stored •{" "}
            <strong>{metrics?.storage.ready_files ?? 0}</strong> ready •{" "}
            <span>{metrics?.storage.watermarked_files ?? 0}</span> watermarked
          </div>
        </div>

        {/* Card 3: Shares & Delivery */}
        <div className="panel" style={{ padding: "20px", margin: 0, borderTop: "3px solid #10b981" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Deliveries & Shares</span>
            <span style={{ fontSize: "1.3rem" }}>🔗</span>
          </div>
          <div style={{ fontSize: "2rem", fontWeight: "700", marginBottom: "8px" }}>
            {metrics?.sharing.total_downloads ?? 0}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <strong>{metrics?.sharing.active_shares ?? 0}</strong> active share links •{" "}
            <span>{metrics?.sharing.total_shares ?? 0}</span> all-time transfers
          </div>
        </div>

        {/* Card 4: Forensic Security */}
        <div className="panel" style={{ padding: "20px", margin: 0, borderTop: "3px solid #f59e0b" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Forensics & Tracing</span>
            <span style={{ fontSize: "1.3rem" }}>🛡️</span>
          </div>
          <div style={{ fontSize: "2rem", fontWeight: "700", marginBottom: "8px" }}>
            {metrics?.forensics.total_watermarks ?? 0}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
            <span>Watermarks embedded</span> •{" "}
            <strong>{metrics?.forensics.total_traces ?? 0}</strong> leak traces run
          </div>
        </div>
      </div>

      {/* Infrastructure Health Status Bar */}
      {health && (
        <div className="panel" style={{ padding: "16px 20px", margin: "0 0 32px 0" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "16px" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Core Infrastructure Status</span>
            <div style={{ display: "flex", gap: "24px", flexWrap: "wrap", fontSize: "0.85rem" }}>
              <div>
                <span className="dim">Database: </span>
                <span style={{ fontWeight: 600, color: "#10b981" }}>PostgreSQL</span> ({health.database.latency_ms}ms)
              </div>
              <div>
                <span className="dim">Object Storage: </span>
                <span style={{ fontWeight: 600, color: health.storage.status === "connected" ? "#10b981" : "#ef4444" }}>
                  MinIO / RustFS
                </span> ({health.storage.latency_ms}ms)
              </div>
            </div>
          </div>
        </div>
      )}

      {/* User Directory Table Section */}
      <div className="panel" style={{ padding: "24px", margin: 0 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: "12px",
            marginBottom: "20px",
          }}
        >
          <div>
            <h3 style={{ margin: 0, fontSize: "1.2rem" }}>User Directory</h3>
            <p className="dim" style={{ margin: "2px 0 0", fontSize: "0.85rem" }}>
              Total of {users.length} registered accounts
            </p>
          </div>
          <input
            type="text"
            placeholder="Search email or display name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{
              padding: "8px 14px",
              borderRadius: "6px",
              border: "1px solid var(--border)",
              background: "var(--bg)",
              color: "inherit",
              maxWidth: "280px",
              fontSize: "0.9rem",
            }}
          />
        </div>

        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.9rem" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left", color: "var(--dim)" }}>
                <th style={{ padding: "10px 12px" }}>User</th>
                <th style={{ padding: "10px 12px" }}>Role</th>
                <th style={{ padding: "10px 12px" }}>Status</th>
                <th style={{ padding: "10px 12px" }}>Files</th>
                <th style={{ padding: "10px 12px" }}>Storage Used</th>
                <th style={{ padding: "10px 12px" }}>Shares</th>
                <th style={{ padding: "10px 12px" }}>Registered</th>
              </tr>
            </thead>
            <tbody>
              {filteredUsers.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ padding: "24px", textAlign: "center", color: "var(--dim)" }}>
                    No users matching &quot;{search}&quot;
                  </td>
                </tr>
              ) : (
                filteredUsers.map((u) => (
                  <tr key={u.user_id} style={{ borderBottom: "1px solid var(--border)" }}>
                    <td style={{ padding: "12px" }}>
                      <div style={{ fontWeight: 600 }}>{u.email}</div>
                      {u.display_name && (
                        <div style={{ fontSize: "0.78rem", color: "var(--dim)" }}>{u.display_name}</div>
                      )}
                    </td>
                    <td style={{ padding: "12px" }}>
                      {u.is_admin ? (
                        <span
                          style={{
                            padding: "3px 8px",
                            borderRadius: "12px",
                            fontSize: "0.75rem",
                            fontWeight: 600,
                            background: "rgba(59, 130, 246, 0.15)",
                            color: "var(--blue)",
                          }}
                        >
                          Admin
                        </span>
                      ) : (
                        <span style={{ color: "var(--dim)", fontSize: "0.85rem" }}>User</span>
                      )}
                    </td>
                    <td style={{ padding: "12px" }}>
                      <span
                        style={{
                          padding: "3px 8px",
                          borderRadius: "12px",
                          fontSize: "0.75rem",
                          fontWeight: 600,
                          background: u.is_active ? "rgba(16, 185, 129, 0.15)" : "rgba(239, 68, 68, 0.15)",
                          color: u.is_active ? "#10b981" : "#ef4444",
                        }}
                      >
                        {u.is_active ? "Active" : "Deactivated"}
                      </span>
                    </td>
                    <td style={{ padding: "12px" }}>{u.files_count}</td>
                    <td style={{ padding: "12px" }}>{formatBytes(u.total_bytes)}</td>
                    <td style={{ padding: "12px" }}>{u.shares_count}</td>
                    <td style={{ padding: "12px", color: "var(--dim)" }}>{formatDate(u.created_at)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
