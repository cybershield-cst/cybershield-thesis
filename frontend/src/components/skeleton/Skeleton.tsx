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
      className={`skeleton-block ${className}`}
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
    <main className="main" data-testid="dashboard-skeleton">
      <div role="status" className="sr-only">Loading dashboard…</div>
      <div className="main-inner" aria-hidden="true">
        <div className="page-head">
          <div className="titles">
            <Skeleton width="120px" height="12px" />
            <Skeleton width="90px" height="36px" />
          </div>
          <div className="row">
            <Skeleton width="96px" height="34px" />
            <Skeleton width="80px" height="34px" />
          </div>
        </div>

        <section className="card files">
          <ul className="file-list">
            {[1, 2, 3, 4, 5].map((i) => (
              <li key={i} className="skeleton-row">
                <Skeleton width="36px" height="36px" style={{ flexShrink: 0 }} />
                <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
                  <Skeleton width={`${40 + (i % 3) * 20}%`} height="14px" />
                  <Skeleton width="100px" height="10px" />
                </div>
                <Skeleton width="64px" height="18px" style={{ borderRadius: "99px" }} />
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
    <main className="main" data-testid="trace-skeleton">
      <div role="status" className="sr-only">Loading trace…</div>
      <div className="main-inner" aria-hidden="true">
        <div className="page-head">
          <div className="titles">
            <Skeleton width="100px" height="12px" />
            <Skeleton width="220px" height="36px" />
          </div>
        </div>

        <section
          className="card"
          style={{
            padding: 32,
            minHeight: 220,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 14,
          }}
        >
          <Skeleton width="48px" height="48px" style={{ borderRadius: "24px" }} />
          <Skeleton width="260px" height="16px" />
          <Skeleton width="180px" height="12px" />
        </section>
      </div>
    </main>
  );
}

export function ReportsCardSkeleton() {
  return (
    <section className="card" aria-hidden="true">
      <div className="stack-sm">
        {[1, 2, 3].map((i) => (
          <div key={i} className="skeleton-row">
            <Skeleton width="36px" height="36px" />
            <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
              <Skeleton width={`${50 + (i % 2) * 25}%`} height="14px" />
              <Skeleton width="140px" height="10px" />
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
    <main className="main" data-testid="reports-skeleton">
      <div role="status" className="sr-only">Loading reports…</div>
      <div className="main-inner" aria-hidden="true">
        <div className="page-head">
          <div className="titles">
            <Skeleton width="90px" height="12px" />
            <Skeleton width="160px" height="36px" />
          </div>
        </div>
        <ReportsCardSkeleton />
      </div>
    </main>
  );
}

export function AccountSkeleton({ loadingMessage = "Loading account…" }: { loadingMessage?: string } = {}) {
  return (
    <main className="main" data-testid="account-skeleton">
      <div role="status" className="sr-only">{loadingMessage}</div>
      <div className="main-inner" aria-hidden="true">
        <div className="page-head">
          <div className="titles">
            <Skeleton width="80px" height="12px" />
            <Skeleton width="200px" height="36px" />
          </div>
        </div>

        <section className="card stack">
          <Skeleton width="120px" height="14px" />
          <Skeleton width="100%" height="42px" />
          <Skeleton width="140px" height="14px" />
          <Skeleton width="100%" height="42px" />
          <Skeleton width="110px" height="36px" />
        </section>
      </div>
    </main>
  );
}
