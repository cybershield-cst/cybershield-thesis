import React, { useState } from "react";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { formatBytes, type TimelinePoint } from "./types";

interface AdminActivityChartProps {
  timeline?: TimelinePoint[];
}

function CustomTooltip({ active, payload, label }: any) {
  const hasData = Boolean(active && payload && payload.length);
  if (!hasData) return null;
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

export function AdminActivityChart({ timeline }: AdminActivityChartProps) {
  const [activeMetric, setActiveMetric] = useState<"bytes" | "files" | "shares">("bytes");

  const chartData = (timeline ?? []).map((pt) => ({
    ...pt,
    megabytes: Math.round((pt.bytes / (1024 * 1024)) * 100) / 100,
  }));

  const metricButtons: Array<{ id: "bytes" | "files" | "shares"; label: string }> = [
    { id: "bytes", label: "Storage (MB)" },
    { id: "files", label: "Packages" },
    { id: "shares", label: "Shares" },
  ];

  return (
    <div className="panel" style={{ padding: "20px", margin: "0 0 20px 0" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px", marginBottom: "16px" }}>
        <div>
          <h3 style={{ margin: 0, fontSize: "1.1rem", fontWeight: 600 }}>Activity Timeline</h3>
          <p className="dim" style={{ margin: "2px 0 0", fontSize: "0.8rem" }}>
            7-day trend
          </p>
        </div>

        <div style={{ display: "flex", gap: "4px", background: "var(--surface)", padding: "3px", borderRadius: "6px", border: "1px solid var(--border)" }}>
          {metricButtons.map((btn) => {
            const isSelected = activeMetric === btn.id;
            return (
              <button
                key={btn.id}
                type="button"
                onClick={() => setActiveMetric(btn.id)}
                style={{
                  fontSize: "0.75rem",
                  padding: "4px 10px",
                  borderRadius: "4px",
                  border: isSelected ? "1px solid var(--border)" : "none",
                  background: isSelected ? "var(--bg)" : "transparent",
                  color: isSelected ? "var(--fg)" : "var(--dim)",
                  cursor: "pointer",
                }}
              >
                {btn.label}
              </button>
            );
          })}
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
              {activeMetric === "bytes" && (
                <Area type="monotone" dataKey="megabytes" stroke="#cbd5e1" strokeWidth={1.5} fillOpacity={1} fill="url(#skeletonFill)" name="Storage (MB)" />
              )}
              {activeMetric === "files" && (
                <Area type="monotone" dataKey="files" stroke="#cbd5e1" strokeWidth={1.5} fillOpacity={1} fill="url(#skeletonFill)" name="Packages" />
              )}
              {activeMetric === "shares" && (
                <Area type="monotone" dataKey="shares" stroke="#cbd5e1" strokeWidth={1.5} fillOpacity={1} fill="url(#skeletonFill)" name="Shares" />
              )}
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

