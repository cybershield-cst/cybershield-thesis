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

type Metric = "megabytes" | "files" | "shares";

const METRICS: Array<{ id: Metric; label: string }> = [
  { id: "megabytes", label: "Storage (MB)" },
  { id: "files", label: "Packages" },
  { id: "shares", label: "Shares" },
];

// Design-system tokens (globals.css); SVG presentation attributes accept var()
const PRIMARY = "var(--color-primary)";
const GRID = "var(--color-border)";
const AXIS = "var(--color-muted)";

function ChartTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  const data = payload[0].payload as TimelinePoint;
  return (
    <div className="chart-tooltip">
      <div className="label">{label} · {data.date}</div>
      <div>Storage <b>{formatBytes(data.bytes)}</b></div>
      <div>Packages <b>{data.files}</b></div>
      <div>Shares <b>{data.shares}</b></div>
    </div>
  );
}

export function AdminActivityChart({ timeline }: { timeline?: TimelinePoint[] }) {
  const [metric, setMetric] = useState<Metric>("megabytes");

  const chartData = (timeline ?? []).map((pt) => ({
    ...pt,
    megabytes: Math.round((pt.bytes / (1024 * 1024)) * 100) / 100,
  }));
  const current = METRICS.find((m) => m.id === metric)!;

  return (
    <section className="card stack" aria-labelledby="activity-title">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div className="stack-sm" style={{ gap: 2 }}>
          <h2 className="h2" id="activity-title">Activity</h2>
          <span className="small muted">Last 7 days</span>
        </div>
        <div className="segmented" role="radiogroup" aria-label="Chart metric">
          {METRICS.map((m) => (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={metric === m.id}
              className={metric === m.id ? "on" : ""}
              onClick={() => setMetric(m.id)}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      {chartData.length === 0 ? (
        <p className="muted chart-empty">No activity history available for the last 7 days.</p>
      ) : (
        <div className="chart" role="img" aria-label={`${current.label} over the last 7 days`}>
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={chartData} margin={{ top: 10, right: 8, left: -20, bottom: 0 }}>
              <defs>
                <linearGradient id="activityFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={PRIMARY} stopOpacity={0.14} />
                  <stop offset="95%" stopColor={PRIMARY} stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="label" stroke={AXIS} fontSize={11} tickLine={false} axisLine={false} />
              <YAxis stroke={AXIS} fontSize={11} tickLine={false} axisLine={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ stroke: GRID }} />
              <Area
                type="monotone"
                dataKey={metric}
                name={current.label}
                stroke={PRIMARY}
                strokeWidth={2}
                fill="url(#activityFill)"
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  );
}
