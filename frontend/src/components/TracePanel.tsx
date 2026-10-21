"use client";

import Link from "next/link";
import { Fragment, useEffect, useState } from "react";
import { api, formatBytes, saveBlob } from "@/lib/api";
import { flushSync } from "react-dom";
import TraceReport, { DEFAULT_PRIVACY, type ReportPrivacy, type ReportVariant } from "./TraceReport";

type Provenance = {
  state: string | null;
  issues: string[];
  checks_passed: string[];
  generator: string | null;
  generator_version: string | null;
  title: string | null;
  signed_by: string | null;
  signer_name: string | null;
  algorithm: string | null;
  signed_at: string | null;
  actions: { action: string; description: string | null }[];
  training_mining: Record<string, string | null>;
  ingredients: { title: string | null; relationship: string | null }[];
  history?: { generator: string | null; title: string | null; signed_by: string | null; signed_at: string | null; actions: (string | null)[] }[];
} | null;

type Exif = { present: boolean; fields: Record<string, string>; gps: boolean; tag_count: number; other_tags: string[] };
type Xmp = { present: boolean; fields: Record<string, string>; ai_opt_out: boolean };

type Analysis = {
  report_id: string; analysed_at: string; analysed_by: string; file_name: string; sha256: string; resync_sizes_checked: number;
  tier4_deep_recovery?: { tier: string; mark_id: string; ecc_valid: boolean } | null;
};

export type Registration = {
  attempted: boolean;
  matched?: boolean;
  candidates_checked?: number;
  layer?: string;
  inliers?: number;
  error?: boolean;
  transform?: { leak_scale: number | null; rotation_deg: number; mirrored: boolean; perspective: boolean; area_covered: number };
};

/** Plain-language description of how a leak was altered, e.g. "cropped to 53% · shrunk to 68%". */
export function describeChanges(t: NonNullable<Registration["transform"]>): string[] {
  const out: string[] = [];
  if (t.area_covered < 0.97) out.push(`cropped to ${Math.round(t.area_covered * 100)}% of the image`);
  if (t.leak_scale && Math.abs(t.leak_scale - 1) > 0.03) out.push(`${t.leak_scale < 1 ? "shrunk" : "enlarged"} to ${Math.round(t.leak_scale * 100)}%`);
  if (Math.abs(t.rotation_deg) >= 0.5) out.push(`rotated ${Math.abs(t.rotation_deg).toFixed(Math.abs(t.rotation_deg) % 1 ? 1 : 0)}°`);
  if (t.mirrored) out.push("mirrored");
  if (t.perspective) out.push("viewed at an angle (e.g. photo of a screen)");
  return out.length ? out : ["no geometric change"];
}

export type TamperRegion = {
  id: number;
  grid: [number, number];
  bbox: [number, number, number, number];
  score: number;
  z_score: number;
};

export type TamperAnalysis = {
  performed: boolean;
  tampered: boolean;
  tampered_pct?: number;
  tampered_tile_count?: number;
  total_tile_count?: number;
  noise_floor?: number;
  sensitivity?: number;
  regions?: TamperRegion[];
  overlay_base64?: string | null;
  reason?: string;
};

type Common = {
  analysis: Analysis;
  registration: Registration;
  file: { format: string; width: number; height: number; bytes: number };
  exif: Exif;
  xmp: Xmp;
  provenance: Provenance;
  tamper?: TamperAnalysis;
};
export type Trace =
  | (Common & { found: false; reason: string })
  | (Common & {
      found: true;
      mark_id: string | null;
      recipient_email: string;
      file_name: string;
      downloaded_at: string;
      share_id: string | null;
      mode: "original" | "proof" | "vault_original";
      visual_only?: boolean;
      /** Set when the leak came from a later re-share of this delivery (custody chain).
       *  `via` = accounts that re-shared it, in order; their recipients are not disclosed. */
      redistribution?: Redistribution;
    });
export type Redistribution = { via: string[]; leaked_mark_id: string; leaked_delivered_at: string };

/** "re-shared by b@x.com, then c@y.com" */
export const viaText = (d: Redistribution) => `re-shared by ${d.via.join(", then ")}`;

type Section = "watermark" | "tamper" | "c2pa" | "exif" | "xmp";

const fmtDate = (s: string) => new Date(s).toLocaleString();

const ACTION_LABELS: Record<string, string> = {
  "c2pa.opened": "Opened from original",
  "c2pa.edited": "Edited",
  "c2pa.created": "Created",
};

function Facts({ rows }: { rows: [string, React.ReactNode][] }) {
  const shown = rows.filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (!shown.length) return null;
  return (
    <dl className="facts">
      {shown.map(([k, v]) => (<Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>))}
    </dl>
  );
}

function WatermarkSection({ r }: { r: Trace }) {
  const reg = r.registration;
  if (!r.found) {
    return (
      <>
        <h3>No match</h3>
        <p className="muted">{r.reason}</p>
        {reg.attempted && (
          <p className="muted small-print">
            {reg.error
              ? "Alignment against your originals failed with an error."
              : `Also compared against ${reg.candidates_checked ?? 0} of your delivered originals, to catch cropped, rotated or mirrored copies: no match.`}
          </p>
        )}
      </>
    );
  }
  const recovered = reg.matched && reg.transform;
  if (r.visual_only || r.mode === "vault_original") {
    return (
      <>
        <div className="callout alert">
          <span className="eyebrow">Visual match found</span>
          <p style={{ margin: 0 }}>
            This image visually matches your vault original <b>{r.file_name}</b> ({reg.inliers ?? 0} feature alignment points).
          </p>
          <p className="muted small-print" style={{ margin: "8px 0 0" }}>
            No delivery watermark was found in the pixels (indicating this copy is from your unwatermarked vault upload or was edited prior to delivery). Check the <b>Tamper / Inpaint</b> tab for localized pixel analysis.
          </p>
        </div>
        <Facts rows={[
          ["Matched file", r.file_name],
          ["Source", "Direct vault original (unwatermarked)"],
          ["Matching points (SIFT)", `${reg.inliers ?? 0} inliers`],
          ...(recovered ? [["Changes detected", describeChanges(reg.transform!).join(" · ")] as [string, string]] : []),
        ]} />
      </>
    );
  }
  return (
    <>
      <div className="callout alert">
        <span className="eyebrow">Match found</span>
        <p style={{ margin: 0 }}>
          This {r.mode === "proof" ? "proof" : "copy"} of <b>{r.file_name}</b> was delivered to{" "}
          <b>{r.recipient_email}</b> on {fmtDate(r.downloaded_at)}.
        </p>
        {r.redistribution && (
          <p style={{ margin: "8px 0 0" }}>
            The leaked copy was not yours directly: your delivery was {viaText(r.redistribution)}, and this file
            came from one of those later deliveries ({fmtDate(r.redistribution.leaked_delivered_at)}). Their
            recipients aren&apos;t shown to you; that account can trace it to its client.
          </p>
        )}
      </div>
      <Facts rows={[
        ["Recipient", r.recipient_email],
        ["File", r.file_name],
        ["Delivered as", r.mode === "proof" ? "Proof (visibly marked)" : "Original"],
        ["Downloaded", fmtDate(r.downloaded_at)],
        ["Mark ID", <code key="m">{r.mark_id}</code>],
        ...(r.redistribution
          ? [["Re-shared by", r.redistribution.via.join(" → ")] as [string, string],
             ["Mark in the leak", <code key="l">{r.redistribution.leaked_mark_id}</code>] as [string, React.ReactNode]]
          : []),
        ["How it was read", recovered ? "Aligned against your original first" : "Read directly"],
        ...(recovered ? [["Changes undone", describeChanges(reg.transform!).join(" · ")] as [string, string]] : []),
      ]} />
      <p className="muted small-print">
        {recovered
          ? `The leak had been altered, so it was matched to your original (${reg.inliers} matching points), put back into place, and then read.`
          : "The invisible mark is in the pixels, so it survives re-saving, compression and resizing even when metadata is stripped."}
      </p>
    </>
  );
}

function C2paSection({ p }: { p: Provenance }) {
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
      <Facts rows={[
        ["Issued by", [p.generator, p.generator_version].filter(Boolean).join(" ")],
        ["Signer", p.signer_name ?? p.signed_by],
        ["Algorithm", p.algorithm],
        ["Signed", p.signed_at ? fmtDate(p.signed_at) : null],
        ["Title", p.title],
        ["Checks passed", `${p.checks_passed.length} integrity checks`],
      ]} />
      {p.actions.length > 0 && (
        <>
          <h4>History</h4>
          <ol className="timeline">
            {p.actions.map((a, i) => (
              <li key={i}><b>{ACTION_LABELS[a.action] ?? a.action}</b>{a.description && <span className="muted"> · {a.description}</span>}</li>
            ))}
          </ol>
        </>
      )}
      {(p.history ?? []).length > 0 && (
        <>
          <h4>Earlier history</h4>
          <p className="muted small-print" style={{ marginTop: 0 }}>
            This copy was made from a file that already carried Content Credentials, e.g. a photo licensed from
            another photographer and re-shared.
          </p>
          <ol className="timeline">
            {p.history!.map((h, i) => (
              <li key={i}>
                <b>{h.generator ?? "Unknown tool"}</b>{h.signed_at && <span className="muted"> · {fmtDate(h.signed_at)}</span>}
                {h.actions.filter(Boolean).length > 0 && <span className="muted"> · {h.actions.filter(Boolean).join(", ")}</span>}
              </li>
            ))}
          </ol>
        </>
      )}
      {mining.length > 0 && (
        <>
          <h4>AI training &amp; data mining</h4>
          <ul className="pill-list">
            {mining.map(([k, v]) => (
              <li key={k}><span className={`badge ${v === "notAllowed" ? "REVOKED" : "READY"}`}>{v === "notAllowed" ? "not allowed" : v}</span> {k.replaceAll("_", " ")}</li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function ExifSection({ e }: { e: Exif }) {
  if (!e.present) {
    return (
      <>
        <h3>No EXIF</h3>
        <p className="muted">The file carries no EXIF metadata.</p>
      </>
    );
  }
  return (
    <>
      <h3>EXIF</h3>
      <p className={e.gps ? "error" : "muted"} style={{ marginTop: 0 }}>
        {e.gps ? "⚠ Contains GPS location data." : "No GPS location data."}
      </p>
      <Facts rows={Object.entries(e.fields)} />
      {e.other_tags.length > 0 && (
        <p className="muted small-print">Other tags: {e.other_tags.join(", ")}</p>
      )}
    </>
  );
}

function TamperSection({ t }: { t?: TamperAnalysis }) {
  const [showOverlay, setShowOverlay] = useState(true);

  if (!t || !t.performed) {
    return (
      <div className="trace-section">
        <h3>Localized Integrity & Inpainting</h3>
        <p className="muted">
          {t?.reason ?? "Pixel-by-pixel tampering audit requires matching the leak against an authentic reference image in your vault."}
        </p>
      </div>
    );
  }

  return (
    <div className="trace-section stack" style={{ gap: 16 }}>
      <div>
        <div className="row" style={{ alignItems: "center", gap: 10 }}>
          <h3 style={{ margin: 0 }}>Integrity & Inpainting Audit</h3>
          <span className={`badge ${t.tampered ? "EXPIRED" : "ACTIVE"}`}>
            {t.tampered ? "Tampering Detected" : "Authentic / Untampered"}
          </span>
        </div>
        <p className="muted small-print" style={{ marginTop: 4 }}>
          {t.tampered
            ? `Statistical outlier detection identified localized pixel and gradient discrepancies (${t.tampered_pct}% of surface across ${t.tampered_tile_count} tiles).`
            : "No localized modifications, pixel tampering, or AI inpainting detected. Surface variation matches background compression noise."}
        </p>
      </div>

      <div className="grid tight" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))" }}>
        <div className="feature" style={{ padding: "10px 14px" }}>
          <span className="eyebrow" style={{ margin: 0 }}>Altered Surface</span>
          <b style={{ fontSize: 18 }}>{t.tampered_pct ?? 0}%</b>
        </div>
        <div className="feature" style={{ padding: "10px 14px" }}>
          <span className="eyebrow" style={{ margin: 0 }}>Modified Tiles</span>
          <b style={{ fontSize: 18 }}>{t.tampered_tile_count ?? 0} <span className="muted" style={{ fontSize: 13 }}>/ {t.total_tile_count ?? 0}</span></b>
        </div>
        <div className="feature" style={{ padding: "10px 14px" }}>
          <span className="eyebrow" style={{ margin: 0 }}>Noise Floor (MAD)</span>
          <b style={{ fontSize: 18 }}>{t.noise_floor ?? 0}</b>
        </div>
        <div className="feature" style={{ padding: "10px 14px" }}>
          <span className="eyebrow" style={{ margin: 0 }}>Cutoff Multiplier</span>
          <b style={{ fontSize: 18 }}>{t.sensitivity ?? 3.5}×</b>
        </div>
      </div>

      {t.overlay_base64 && (
        <div className="stack" style={{ gap: 8 }}>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <span className="eyebrow" style={{ margin: 0 }}>Tamper Heatmap Overlay</span>
            <label className="check-row" style={{ fontSize: 13, cursor: "pointer" }}>
              <input type="checkbox" checked={showOverlay} onChange={(e) => setShowOverlay(e.target.checked)} />
              Show bounding boxes
            </label>
          </div>
          <div style={{ position: "relative", borderRadius: 8, overflow: "hidden", border: "1px solid var(--border)", background: "#111", maxHeight: 440, display: "flex", justifyContent: "center" }}>
            <img
              src={t.overlay_base64}
              alt="Tamper Localization Heatmap"
              style={{
                maxWidth: "100%",
                maxHeight: 440,
                objectFit: "contain",
                filter: showOverlay ? "none" : "grayscale(30%)",
              }}
            />
          </div>
          <p className="muted small-print">
            Red boxes mark regions where local pixel frequency and gradients exceed {t.sensitivity}× standard deviations above the baseline compression floor.
          </p>
        </div>
      )}

      {t.regions && t.regions.length > 0 && (
        <details className="stack" style={{ gap: 8 }}>
          <summary className="small muted" style={{ cursor: "pointer" }}>
            View {t.regions.length} detected tile coordinates
          </summary>
          <div style={{ maxHeight: 180, overflowY: "auto", fontSize: 12, fontFamily: "monospace", background: "var(--code-bg, #0d1117)", padding: 8, borderRadius: 6 }}>
            {t.regions.map((r) => (
              <div key={r.id} style={{ padding: "2px 0" }}>
                Tile #{r.id} [Row {r.grid[0]}, Col {r.grid[1]}] · BBox: [{r.bbox.join(", ")}] · Score: {r.score} · Z: {r.z_score}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

function XmpSection({ x }: { x: Xmp }) {
  if (!x.present) {
    return (
      <>
        <h3>No XMP</h3>
        <p className="muted">No creator, rights or AI opt-out information is embedded.</p>
      </>
    );
  }
  return (
    <>
      <h3>XMP rights</h3>
      <p style={{ marginTop: 0 }}>
        {x.ai_opt_out
          ? <span className="badge REVOKED">AI training reserved</span>
          : <span className="badge EXPIRED">No AI opt-out</span>}
      </p>
      <Facts rows={Object.entries(x.fields)} />
    </>
  );
}

/** Fill in any section the API didn't send (e.g. an older API version), so a
 *  missing section shows as "not found" instead of crashing the page. */
export function normalize(r: Partial<Trace>): Trace {
  return {
    ...r,
    found: r.found ?? false,
    reason: "reason" in r ? r.reason : "",
    analysis: r.analysis ?? {
      report_id: "—", analysed_at: new Date().toISOString(), analysed_by: "—", file_name: "—", sha256: "—", resync_sizes_checked: 0,
    },
    file: r.file ?? { format: "?", width: 0, height: 0, bytes: 0 },
    registration: r.registration ?? { attempted: false },
    exif: { present: false, fields: {}, gps: false, tag_count: 0, other_tags: [], ...r.exif },
    xmp: { present: false, fields: {}, ai_opt_out: false, ...r.xmp },
    tamper: r.tamper ?? { performed: false, tampered: false },
    provenance: r.provenance
      ? {
          ...r.provenance,
          history: r.provenance.history ?? [],
          issues: r.provenance.issues ?? [],
          checks_passed: r.provenance.checks_passed ?? [],
          actions: r.provenance.actions ?? [],
          training_mining: r.provenance.training_mining ?? {},
          ingredients: r.provenance.ingredients ?? [],
        }
      : null,
  } as Trace;
}

/** The results view (section list, details, reports). Used for a fresh trace and
 *  for a saved report; `actions` adds extra buttons (Save, Delete…). */
export function TraceResult({ result, raw, privacy = DEFAULT_PRIVACY, actions }: {
  result: Trace; raw: unknown; privacy?: ReportPrivacy; actions?: React.ReactNode;
}) {
  const [section, setSection] = useState<Section>(
    result.tamper?.performed && result.tamper.tampered ? "tamper" : "watermark"
  );
  const [variant, setVariant] = useState<ReportVariant>("simple");

  function printReport(r: Trace, v: ReportVariant) {
    // Render the chosen report before the print dialog snapshots the page
    flushSync(() => setVariant(v));
    const previous = document.title;
    document.title = reportName(r, v);
    window.addEventListener("afterprint", () => { document.title = previous; }, { once: true });
    window.print();
  }

  const nav: { id: Section; label: string; state: "hit" | "none" | "warn" }[] = [
    {
      id: "watermark",
      label: "Watermark",
      state: result.found && !result.visual_only ? "hit" : result.found && result.visual_only ? "warn" : "none",
    },
    {
      id: "tamper",
      label: "Tamper / Inpaint",
      state: result.tamper?.performed
        ? (result.tamper.tampered ? "warn" : "hit")
        : "none",
    },
    { id: "c2pa", label: "C2PA", state: result.provenance ? (result.provenance.state === "Valid" ? "hit" : "warn") : "none" },
    { id: "exif", label: "EXIF", state: result.exif.gps ? "warn" : result.exif.present ? "hit" : "none" },
    { id: "xmp", label: "XMP rights", state: result.xmp.present ? "hit" : "none" },
  ];

  return (
    <>
      <section className="card trace-layout">
        <nav className="trace-nav" aria-label="Trace results">
          {nav.map((n) => (
            <button
              key={n.id}
              className={`trace-tab ${section === n.id ? "active" : ""}`}
              aria-current={section === n.id}
              onClick={() => setSection(n.id)}
            >
              <span className={`dot ${n.state}`} aria-hidden="true" />
              {n.label}
            </button>
          ))}
          <p className="muted small-print trace-file">
            {result.file.format} · {result.file.width}×{result.file.height} · {formatBytes(result.file.bytes)}
          </p>
          {actions && <div className="trace-actions">{actions}</div>}
          <div className="trace-actions">
            <span className="eyebrow" style={{ margin: "0 0 2px" }}>Reports (PDF)</span>
            <button className="small" onClick={() => printReport(result, "simple")}>Simple report</button>
            <button className="secondary small" onClick={() => printReport(result, "full")}>Full forensic report</button>
            <button className="secondary small" onClick={() => exportJson(result, raw)}>Export JSON</button>
          </div>
        </nav>
        <div className="trace-body">
          {section === "watermark" && <WatermarkSection r={result} />}
          {section === "tamper" && <TamperSection t={result.tamper} />}
          {section === "c2pa" && <C2paSection p={result.provenance} />}
          {section === "exif" && <ExifSection e={result.exif} />}
          {section === "xmp" && <XmpSection x={result.xmp} />}
        </div>
      </section>
      <TraceReport r={result} variant={variant} privacy={privacy} />
    </>
  );
}

/** Upload a leaked image, trace it, and optionally save the result to My reports. */
export default function TracePanel({ onError, privacy = DEFAULT_PRIVACY }: {
  onError: (e: unknown) => void; privacy?: ReportPrivacy;
}) {
  const [result, setResult] = useState<Trace | null>(null);
  const [raw, setRaw] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (!busy) {
      setElapsed(0);
      return;
    }
    const start = Date.now();
    const timer = setInterval(() => {
      setElapsed(Math.floor((Date.now() - start) / 1000));
    }, 250);
    return () => clearInterval(timer);
  }, [busy]);

  async function trace(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const file = new FormData(e.currentTarget).get("file") as File;
    const body = new FormData();
    body.append("file", file);
    setBusy(true);
    setResult(null);
    setSaved(false);
    try {
      const data = await api<Partial<Trace>>("/forensics/trace", { method: "POST", body });
      setRaw(data);
      setResult(normalize(data));
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!result) return;
    const title = prompt("Name this report (optional)", result.analysis.file_name);
    if (title === null) return; // cancelled
    setSaving(true);
    try {
      await api("/forensics/reports", { method: "POST", body: JSON.stringify({ report_id: result.analysis.report_id, title }) });
      setSaved(true);
    } catch (err) {
      onError(err);
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <section className="card">
        <form className="row" onSubmit={trace}>
          <input name="file" type="file" accept="image/*,.heic,.heif" required style={{ flex: "1 1 260px" }} />
          <button disabled={busy} className="trace-submit-btn">
            {busy && <span className="trace-spinner-inline" aria-hidden="true" />}
            {busy ? "Analysing…" : "Trace"}
          </button>
        </form>
      </section>

      {busy && (
        <section className="card trace-loading-card" aria-live="polite" aria-busy="true">
          <div className="trace-loading-body">
            <div className="trace-spinner" aria-label="Loading spinner" />
            <div className="trace-loading-details">
              <h3 className="trace-loading-title">
                {elapsed < 3
                  ? "Extracting metadata and frequency lattice marks…"
                  : elapsed < 8
                  ? "Testing multi-scale resynchronization and phase shifts…"
                  : elapsed < 18
                  ? "SIFT feature alignment against vault originals…"
                  : "Running localized tamper analysis & neural verification…"}
              </h3>
              <p className="muted small-print" style={{ margin: "4px 0 0" }}>
                Forensic pipeline active · {elapsed}s elapsed (deep alignment may take up to 45s)
              </p>
            </div>
          </div>
          <div className="trace-progress-track">
            <div className="trace-progress-bar" />
          </div>
        </section>
      )}

      {result && (
        <TraceResult
          result={result}
          raw={raw}
          privacy={privacy}
          actions={
            saved
              ? <Link href="/reports" className="button secondary small">Saved · open My reports</Link>
              : <button className="small" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save to My reports"}</button>
          }
        />
      )}
    </>
  );
}

/** Also the PDF's suggested file name (browsers use document.title when saving as PDF). */
function reportName(r: Trace, kind: ReportVariant | "data") {
  const day = r.analysis.analysed_at.slice(0, 10);
  const base = r.analysis.file_name.replace(/\.[^.]+$/, "").replace(/[^\w.-]+/g, "_").slice(0, 60) || "image";
  const label = { simple: "trace-summary", full: "forensic-report", data: "trace-data" }[kind];
  return `${label}_${base}_${day}`;
}

/** Exports the server's data exactly as returned, not the display-normalised copy. */
function exportJson(r: Trace, raw: unknown) {
  const blob = new Blob([JSON.stringify(raw, null, 2)], { type: "application/json" });
  saveBlob(blob, `${reportName(r, "data")}.json`);
}
