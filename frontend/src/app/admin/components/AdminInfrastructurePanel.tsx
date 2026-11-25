import React from "react";
import { type SystemHealth } from "./types";

function Service({ name, status, latency }: { name: string; status?: string; latency?: number }) {
  const up = status === "connected";
  return (
    <div className="health-row">
      <span className="service">
        {name}
        {up && latency !== undefined && <span className="mono muted">{latency} ms</span>}
      </span>
      <span className="service-status">
        <span className={`dot ${up ? "hit" : "bad"}`} aria-hidden="true" />
        <span className={up ? "ok" : "err"}>{status ? (up ? "Connected" : "Unreachable") : "n/a"}</span>
      </span>
    </div>
  );
}

const QUEUES: Array<[keyof NonNullable<SystemHealth["queue"]>["queues"], string]> = [
  ["ingest", "cst.ingest"],
  ["prepare", "cst.prepare"],
  ["delivery", "cst.delivery"],
  ["forensics", "cst.forensics"],
];

export function AdminInfrastructurePanel({ health }: { health: SystemHealth }) {
  return (
    <section className="card stack" aria-labelledby="infra-title">
      <h2 className="h2" id="infra-title">Infrastructure status</h2>
      <div className="health">
        <Service name="Database · PostgreSQL" status={health.database.status} latency={health.database.latency_ms} />
        <Service name="Object storage · MinIO / RustFS" status={health.storage.status} latency={health.storage.latency_ms} />
        <Service name="Message broker · RabbitMQ" status={health.queue?.status} latency={health.queue?.latency_ms} />
      </div>
      {health.queue && (
        <div className="stack-sm">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <span className="label">Queue depth</span>
            <span className="small">
              <b>{health.queue.pending_jobs}</b> in flight
            </span>
          </div>
          <div className="row" style={{ gap: 6 }}>
            {QUEUES.map(([key, name]) => (
              <span key={key} className="badge">
                {name} · {health.queue!.queues[key]}
              </span>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
