"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import {
  type MetricsData,
  type AdminUser,
  type SystemHealth,
} from "./components/types";
import {
  LockSkeletonIcon,
  RefreshSkeletonIcon,
} from "./components/AdminIcons";
import { AdminKpiCards } from "./components/AdminKpiCards";
import { AdminInfrastructurePanel } from "./components/AdminInfrastructurePanel";
import { AdminActivityChart } from "./components/AdminActivityChart";
import { AdminUserTable } from "./components/AdminUserTable";

export default function AdminDashboardPage() {
  const [loading, setLoading] = useState(true);
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null);
  const [currentUserId, setCurrentUserId] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<MetricsData | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [refreshing, setRefreshing] = useState(false);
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

      {/* KPI Cards */}
      <AdminKpiCards metrics={metrics} />

      {/* Infrastructure & Queue Health */}
      {health && <AdminInfrastructurePanel health={health} />}

      {/* Activity Timeline Chart */}
      <AdminActivityChart timeline={metrics?.timeline} />

      {/* User Directory Table */}
      <AdminUserTable
        users={users}
        currentUserId={currentUserId}
        actionLoadingId={actionLoadingId}
        onToggleRole={handleToggleRole}
        onToggleStatus={handleToggleStatus}
      />
    </div>
  );
}
