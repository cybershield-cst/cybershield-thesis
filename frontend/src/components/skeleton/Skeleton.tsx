import React from "react";

export function Skeleton({
  className = "",
  style,
  width,
  height,
}: {
  className?: string;
  style?: React.CSSProperties;
  width?: string | number;
  height?: string | number;
}) {
  return (
    <div
      aria-hidden="true"
      className={`skeleton-shimmer ${className}`}
      style={{
        width,
        height,
        ...style,
      }}
    />
  );
}

export function DashboardSkeleton() {
  return (
    <main data-testid="dashboard-skeleton">
      <div role="status" className="sr-only">Loading dashboard…</div>
      <div aria-hidden="true">
        <nav className="top">
          <div>
            <Skeleton width="120px" height="14px" style={{ marginBottom: 6 }} />
            <Skeleton width="90px" height="32px" />
          </div>
        </nav>

        <div className="toolbar">
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <Skeleton width="80px" height="24px" />
          </div>
          <div className="actions" style={{ display: "flex", gap: 8 }}>
            <Skeleton width="90px" height="32px" />
            <Skeleton width="70px" height="32px" />
          </div>
        </div>

        <section className="card files">
          <ul className="file-list" style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {[1, 2, 3, 4, 5].map((i) => (
              <li key={i} className="skeleton-row">
                <Skeleton width="36px" height="36px" style={{ flexShrink: 0 }} />
                <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
                  <Skeleton width={`${40 + (i % 3) * 20}%`} height="16px" />
                  <Skeleton width="100px" height="12px" />
                </div>
                <Skeleton width="60px" height="24px" style={{ borderRadius: "12px" }} />
                <Skeleton width="70px" height="28px" />
              </li>
            ))}
          </ul>
        </section>
      </div>
    </main>
  );
}

export function TraceSkeleton() {
  return (
    <main className="wide" data-testid="trace-skeleton">
      <div role="status" className="sr-only">Loading trace…</div>
      <div aria-hidden="true">
        <Skeleton width="100px" height="14px" style={{ marginBottom: 6 }} />
        <Skeleton width="220px" height="32px" style={{ marginBottom: 20 }} />

        <section
          className="card"
          style={{
            padding: 32,
            textAlign: "center",
            minHeight: 240,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 16,
          }}
        >
          <Skeleton width="48px" height="48px" style={{ borderRadius: "24px" }} />
          <Skeleton width="280px" height="18px" />
          <Skeleton width="180px" height="14px" />
        </section>
      </div>
    </main>
  );
}

export function ReportsCardSkeleton() {
  return (
    <section className="card" aria-hidden="true">
      <div style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
        {[1, 2, 3].map((i) => (
          <div key={i} className="skeleton-row" style={{ padding: "12px 0" }}>
            <Skeleton width="36px" height="36px" />
            <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
              <Skeleton width={`${50 + (i % 2) * 25}%`} height="16px" />
              <Skeleton width="140px" height="12px" />
            </div>
            <Skeleton width="80px" height="28px" />
          </div>
        ))}
      </div>
    </section>
  );
}

export function ReportsSkeleton() {
  return (
    <main className="wide" data-testid="reports-skeleton">
      <div role="status" className="sr-only">Loading reports…</div>
      <div aria-hidden="true">
        <Skeleton width="90px" height="14px" style={{ marginBottom: 6 }} />
        <Skeleton width="160px" height="32px" style={{ marginBottom: 20 }} />
      </div>
      <ReportsCardSkeleton />
    </main>
  );
}

export function AccountSkeleton({ loadingMessage = "Loading account…" }: { loadingMessage?: string } = {}) {
  return (
    <main data-testid="account-skeleton">
      <div role="status" className="sr-only">{loadingMessage}</div>
      <div aria-hidden="true">
        <Skeleton width="80px" height="14px" style={{ marginBottom: 6 }} />
        <Skeleton width="200px" height="32px" style={{ marginBottom: 20 }} />

        <section className="card" style={{ padding: 24, display: "flex", flexDirection: "column", gap: 16 }}>
          <Skeleton width="120px" height="16px" />
          <Skeleton width="100%" height="40px" />
          <Skeleton width="140px" height="16px" />
          <Skeleton width="100%" height="40px" />
          <Skeleton width="100px" height="36px" style={{ marginTop: 8 }} />
        </section>
      </div>
    </main>
  );
}

