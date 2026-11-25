"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { PageHead } from "@/components/Brand";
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
        prev.map((u) =>
          u.user_id === userId ? { ...u, is_active: targetActive, suspended_by_admin: !targetActive } : u
        )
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
      <main className="main">
        <div className="main-inner">
          <p className="muted" role="status">Verifying administrator credentials…</p>
        </div>
      </main>
    );
  }

  if (isAdmin === false) {
    return (
      <main className="main">
        <div className="main-inner">
          <section className="card stack access-denied">
            <span className="muted"><LockSkeletonIcon /></span>
            <span className="label eyebrow danger">Admin only</span>
            <h1 className="h2">Access restricted</h1>
            <p className="muted">This control center requires administrator privileges.</p>
            <div>
              <Link href="/dashboard" className="btn">Return to My files</Link>
            </div>
          </section>
        </div>
      </main>
    );
  }

  const healthy = health?.status === "healthy";

  return (
    <main className="main">
      <div className="main-inner">
        <PageHead
          eyebrow="Platform control center"
          title="Admin dashboard"
          actions={
            <>
              {health && (
                <span className={`badge ${healthy ? "ready" : "processing"}`} role="status">
                  {healthy ? "All systems healthy" : "Degraded"}
                </span>
              )}
              <button type="button" onClick={loadData} disabled={refreshing} className="btn secondary small">
                <RefreshSkeletonIcon />
                <span>{refreshing ? "Refreshing…" : "Refresh"}</span>
              </button>
            </>
          }
        />

        {actionError && (
          <div className="callout alert" role="alert">
            {actionError}
          </div>
        )}

        <AdminKpiCards metrics={metrics} />

        <div className="split-main">
          <AdminActivityChart timeline={metrics?.timeline} />
          {health && <AdminInfrastructurePanel health={health} />}
        </div>

        <AdminUserTable
          users={users}
          currentUserId={currentUserId}
          actionLoadingId={actionLoadingId}
          onToggleRole={handleToggleRole}
          onToggleStatus={handleToggleStatus}
        />
      </div>
    </main>
  );
}
