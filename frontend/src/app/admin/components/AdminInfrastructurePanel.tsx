import React from "react";
import { type SystemHealth } from "./types";

interface AdminInfrastructurePanelProps {
  health: SystemHealth;
}

export function AdminInfrastructurePanel({ health }: AdminInfrastructurePanelProps) {
  return (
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
            <span style={{ color: "var(--fg)", fontWeight: 500 }}>MinIO / RustFS</span> ({health.storage.latency_ms}ms)
          </div>
          <div>
            <span>Message Broker: </span>
            <span style={{ color: "var(--fg)", fontWeight: 500 }}>RabbitMQ</span>{" "}
            ({health.queue ? `${health.queue.latency_ms}ms` : "n/a"})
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
  );
}

