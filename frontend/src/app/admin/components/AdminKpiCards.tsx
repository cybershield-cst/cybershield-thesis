import React from "react";
import { formatBytes, type MetricsData } from "./types";
import {
  UsersSkeletonIcon,
  StorageSkeletonIcon,
  SharesSkeletonIcon,
  ShieldSkeletonIcon,
} from "./AdminIcons";

function UsersCard({ users }: { users?: MetricsData["users"] }) {
  const total = users?.total ?? 0;
  const active = users?.active ?? 0;
  const deactivated = users?.deactivated ?? 0;
  const new7d = users?.new_7d ?? 0;

  return (
    <div className="panel" style={{ padding: "20px", margin: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
        <span className="eyebrow" style={{ margin: 0 }}>Users</span>
        <span style={{ color: "var(--dim)" }}><UsersSkeletonIcon /></span>
      </div>
      <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
        {total}
      </div>
      <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
        <span>{active} active</span> •{" "}
        <span>{deactivated} deactivated</span> •{" "}
        <span>+{new7d} this week</span>
      </div>
    </div>
  );
}

function StorageCard({ storage }: { storage?: MetricsData["storage"] }) {
  const totalFiles = storage?.total_files ?? 0;
  const readyFiles = storage?.ready_files ?? 0;
  const watermarkedFiles = storage?.watermarked_files ?? 0;

  return (
    <div className="panel" style={{ padding: "20px", margin: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
        <span className="eyebrow" style={{ margin: 0 }}>Vault Storage</span>
        <span style={{ color: "var(--dim)" }}><StorageSkeletonIcon /></span>
      </div>
      <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
        {formatBytes(storage?.total_bytes)}
      </div>
      <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
        <span>{totalFiles} packages</span> •{" "}
        <span>{readyFiles} ready</span> •{" "}
        <span>{watermarkedFiles} watermarked</span>
      </div>
    </div>
  );
}

function SharesCard({ sharing }: { sharing?: MetricsData["sharing"] }) {
  const downloads = sharing?.total_downloads ?? 0;
  const activeShares = sharing?.active_shares ?? 0;
  const totalShares = sharing?.total_shares ?? 0;

  return (
    <div className="panel" style={{ padding: "20px", margin: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
        <span className="eyebrow" style={{ margin: 0 }}>Deliveries & Shares</span>
        <span style={{ color: "var(--dim)" }}><SharesSkeletonIcon /></span>
      </div>
      <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
        {downloads}
      </div>
      <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
        <span>{activeShares} active links</span> •{" "}
        <span>{totalShares} transfers</span>
      </div>
    </div>
  );
}

function ForensicsCard({ forensics }: { forensics?: MetricsData["forensics"] }) {
  const watermarks = forensics?.total_watermarks ?? 0;
  const traces = forensics?.total_traces ?? 0;

  return (
    <div className="panel" style={{ padding: "20px", margin: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
        <span className="eyebrow" style={{ margin: 0 }}>Forensics & Tracing</span>
        <span style={{ color: "var(--dim)" }}><ShieldSkeletonIcon /></span>
      </div>
      <div style={{ fontSize: "1.9rem", fontWeight: "600", marginBottom: "8px" }}>
        {watermarks}
      </div>
      <div style={{ fontSize: "0.82rem", color: "var(--dim)" }}>
        <span>Watermarks embedded</span> •{" "}
        <span>{traces} leak traces</span>
      </div>
    </div>
  );
}

export function AdminKpiCards({ metrics }: { metrics: MetricsData | null }) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
        gap: "16px",
        marginBottom: "20px",
      }}
    >
      <UsersCard users={metrics?.users} />
      <StorageCard storage={metrics?.storage} />
      <SharesCard sharing={metrics?.sharing} />
      <ForensicsCard forensics={metrics?.forensics} />
    </div>
  );
}
