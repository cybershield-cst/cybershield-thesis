import React from "react";
import { ACTION_LABELS, Facts, fmtDate, type Provenance } from "./types";

function C2paHistory({ actions }: { actions: { action: string; description: string | null }[] }) {
  if (!actions.length) return null;
  return (
    <>
      <h4>History</h4>
      <ol className="timeline">
        {actions.map((a, i) => (
          <li key={i}>
            <b>{ACTION_LABELS[a.action] ?? a.action}</b>
            {a.description && <span className="muted"> · {a.description}</span>}
          </li>
        ))}
      </ol>
    </>
  );
}

function C2paEarlierHistory({
  history,
}: {
  history?: {
    generator: string | null;
    title: string | null;
    signed_by: string | null;
    signed_at: string | null;
    actions: (string | null)[];
  }[];
}) {
  const items = history ?? [];
  if (!items.length) return null;

  return (
    <>
      <h4>Earlier history</h4>
      <p className="muted small-print" style={{ marginTop: 0 }}>
        This copy was made from a file that already carried Content Credentials, e.g. a photo licensed from
        another photographer and re-shared.
      </p>
      <ol className="timeline">
        {items.map((h, i) => {
          const validActions = h.actions.filter(Boolean);
          return (
            <li key={i}>
              <b>{h.generator ?? "Unknown tool"}</b>
              {h.signed_at && <span className="muted"> · {fmtDate(h.signed_at)}</span>}
              {validActions.length > 0 && <span className="muted"> · {validActions.join(", ")}</span>}
            </li>
          );
        })}
      </ol>
    </>
  );
}

function C2paDataMining({ mining }: { mining: [string, string | null][] }) {
  if (!mining.length) return null;
  return (
    <>
      <h4>AI training &amp; data mining</h4>
      <ul className="pill-list">
        {mining.map(([k, v]) => (
          <li key={k}>
            <span className={`badge ${v === "notAllowed" ? "REVOKED" : "READY"}`}>
              {v === "notAllowed" ? "not allowed" : v}
            </span>{" "}
            {k.replaceAll("_", " ")}
          </li>
        ))}
      </ul>
    </>
  );
}

export function C2paSection({ p }: { p: Provenance }) {
  if (!p) {
    return (
      <>
        <h3>No Content Credentials</h3>
        <p className="muted">
          This file has no C2PA manifest. Re-saving, editing or uploading to most platforms strips it, so its absence
          doesn&apos;t mean the file isn&apos;t ours: check the Watermark section.
        </p>
      </>
    );
  }

  const onlyUntrusted = p.issues.length > 0 && p.issues.every((i) => i === "signingCredential.untrusted");
  const mining = Object.entries(p.training_mining);

  return (
    <>
      <h3>
        Content Credentials: <span className={p.state === "Valid" ? "ok-text" : "error"}>{p.state}</span>
      </h3>
      {p.issues.length > 0 && (
        <p className="muted small-print">
          {onlyUntrusted
            ? "The signature is valid, but the signing certificate isn't on the public C2PA trust list (development certificate)."
            : `Problems: ${p.issues.join(", ")}`}
        </p>
      )}
      <Facts
        rows={[
          ["Issued by", [p.generator, p.generator_version].filter(Boolean).join(" ")],
          ["Signer", p.signer_name ?? p.signed_by],
          ["Algorithm", p.algorithm],
          ["Signed", p.signed_at ? fmtDate(p.signed_at) : null],
          ["Title", p.title],
          ["Checks passed", `${p.checks_passed.length} integrity checks`],
        ]}
      />
      <C2paHistory actions={p.actions} />
      <C2paEarlierHistory history={p.history} />
      <C2paDataMining mining={mining} />
    </>
  );
}

