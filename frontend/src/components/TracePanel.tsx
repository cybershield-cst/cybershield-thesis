"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { api, formatBytes } from "@/lib/api";
import TraceReport, { DEFAULT_PRIVACY, type ReportPrivacy, type ReportVariant } from "./TraceReport";
import { uploadAndTraceFile } from "./trace/TraceService";
import { WatermarkSection } from "./trace/WatermarkSection";
import { C2paSection } from "./trace/C2paSection";
import { ExifSection, XmpSection } from "./trace/MetadataSections";
import {
  describeChanges,
  exportJson,
  normalize,
  reportName,
  viaText,
  type Common,
  type Exif,
  type ForensicsQueueStatus,
  type Provenance,
  type Redistribution,
  type Registration,
  type Section,
  type Trace,
  type Xmp,
} from "./trace/types";

// Re-export types & helpers for backward compatibility
export {
  describeChanges,
  normalize,
  viaText,
  type Common,
  type Exif,
  type Provenance,
  type Redistribution,
  type Registration,
  type Trace,
  type Xmp,
};

function getWatermarkNavState(r: Trace): "hit" | "warn" | "none" {
  if (!r.found) return "none";
  return r.visual_only || r.analysis?.tier4_deep_recovery?.low_confidence ? "warn" : "hit";
}

function getC2paNavState(p: Trace["provenance"]): "hit" | "warn" | "none" {
  if (!p) return "none";
  return p.state === "Valid" ? "hit" : "warn";
}

function getExifNavState(exif: Trace["exif"]): "hit" | "warn" | "none" {
  if (exif.gps) return "warn";
  return exif.present ? "hit" : "none";
}

function getNavItems(result: Trace) {
  return [
    { id: "watermark" as const, label: "Watermark", state: getWatermarkNavState(result) },
    { id: "c2pa" as const, label: "C2PA", state: getC2paNavState(result.provenance) },
    { id: "exif" as const, label: "EXIF", state: getExifNavState(result.exif) },
    { id: "xmp" as const, label: "XMP rights", state: result.xmp.present ? ("hit" as const) : ("none" as const) },
  ];
}

function printReport(r: Trace, v: ReportVariant, setVariant: (v: ReportVariant) => void) {
  flushSync(() => setVariant(v));
  const previous = document.title;
  document.title = reportName(r, v);
  window.addEventListener("afterprint", () => { document.title = previous; }, { once: true });
  window.print();
}

/** The results view (section list, details, reports). Used for a fresh trace and
 *  for a saved report; `actions` adds extra buttons (Save, Delete…). */
export function TraceResult({
  result,
  raw,
  privacy = DEFAULT_PRIVACY,
  actions,
}: {
  result: Trace;
  raw: unknown;
  privacy?: ReportPrivacy;
  actions?: React.ReactNode;
}) {
  const [section, setSection] = useState<Section>("watermark");
  const [variant, setVariant] = useState<ReportVariant>("simple");

  const nav = getNavItems(result);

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
            <button className="small" onClick={() => printReport(result, "simple", setVariant)}>Simple report</button>
            <button className="secondary small" onClick={() => printReport(result, "full", setVariant)}>Full forensic report</button>
            <button className="secondary small" onClick={() => exportJson(result, raw)}>Export JSON</button>
          </div>
        </nav>
        <div className="trace-body">
          {section === "watermark" && <WatermarkSection r={result} />}
          {section === "c2pa" && <C2paSection p={result.provenance} />}
          {section === "exif" && <ExifSection e={result.exif} />}
          {section === "xmp" && <XmpSection x={result.xmp} />}
        </div>
      </section>
      <TraceReport r={result} variant={variant} privacy={privacy} />
    </>
  );
}

function getLoadingStatusMessage(elapsed: number): string {
  if (elapsed < 3) return "Extracting metadata and frequency lattice marks…";
  if (elapsed < 8) return "Testing multi-scale resynchronization and phase shifts…";
  if (elapsed < 18) return "SIFT feature alignment against vault originals…";
  return "Running deep semantic neural decoding (Adobe TrustMark ONNX)…";
}

function TraceLoadingCard({
  elapsed,
  queueStatus,
}: {
  elapsed: number;
  queueStatus?: ForensicsQueueStatus | null;
}) {
  const isQueued = queueStatus?.status === "QUEUED" && (queueStatus.queue_position ?? 0) > 0;
  const queuePos = queueStatus?.queue_position;
  const estWait = queueStatus?.estimated_wait_s;

  let title: string;
  let subtitle: string;
  let pillText: string;
  let pillClass: string;

  if (isQueued) {
    title = `Waiting in queue (Position #${queuePos})`;
    subtitle = `Estimated wait: ~${estWait ?? (queuePos! * 8)}s · ${elapsed}s elapsed`;
    pillText = `Queue #${queuePos}`;
    pillClass = "badge PROCESSING";
  } else {
    title = getLoadingStatusMessage(elapsed);
    subtitle = `Forensic pipeline active · ${elapsed}s elapsed (deep alignment may take up to 45s)`;
    pillText = "Analyzing";
    pillClass = "badge ACTIVE";
  }

  return (
    <section className="card trace-loading-card" aria-live="polite" aria-busy="true">
      <div className="trace-loading-body">
        <div className="trace-spinner" aria-label="Loading spinner" />
        <div className="trace-loading-details">
          <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "4px" }}>
            <span className={pillClass}>{pillText}</span>
            <h3 className="trace-loading-title" style={{ margin: 0 }}>{title}</h3>
          </div>
          <p className="muted small-print" style={{ margin: 0 }}>
            {subtitle}
          </p>
        </div>
      </div>
      <div className="trace-progress-track">
        <div className="trace-progress-bar" />
      </div>
    </section>
  );
}

const SUPPORTED_IMAGE_EXTS = new Set([
  "jpg", "jpeg", "png", "webp", "tiff", "tif", "bmp", "heic", "heif", "mpo",
]);

const SUPPORTED_IMAGE_MIMES = new Set([
  "image/jpeg",
  "image/png",
  "image/webp",
  "image/tiff",
  "image/bmp",
  "image/x-ms-bmp",
  "image/heic",
  "image/heif",
  "image/mpo",
  "image/x-mpo",
]);

/**
 * Checks if a candidate file is an empty placeholder emitted by some browser implementations.
 *
 * @param file - The file to inspect.
 * @returns True if the file has no name and zero bytes.
 */
function isEmptyPlaceholderFile(file: File): boolean {
  return !file.name && file.size === 0;
}

/**
 * Extracts the uploaded file from the HTML form element or its file input.
 *
 * @param form - The HTML form submitted by the user.
 * @returns The File instance if present and valid, null otherwise.
 */
function extractUploadedFile(form: HTMLFormElement): File | null {
  const input = form.querySelector<HTMLInputElement>("input[type=file][name=file]");
  const candidate = input?.files?.[0] ?? (new FormData(form).get("file") as File | null);
  if (!candidate) return null;
  if (candidate instanceof File && isEmptyPlaceholderFile(candidate)) return null;
  return candidate;
}

/**
 * Validates that an uploaded file matches backend-supported image formats.
 * Rejects unsupported image formats such as GIF, SVG, and AVIF.
 *
 * @param file - The file to validate.
 * @returns True if the file is a supported image format, false otherwise.
 */
export function isValidImageFile(file: File): boolean {
  const ext = file.name ? file.name.split(".").pop()?.toLowerCase() : undefined;
  const isExtSupported = Boolean(ext && SUPPORTED_IMAGE_EXTS.has(ext));

  if (file.type) {
    if (!SUPPORTED_IMAGE_MIMES.has(file.type)) {
      return false;
    }
    return true;
  }

  return isExtSupported;
}

/** Upload a leaked image, trace it, and optionally save the result to My reports. */
export default function TracePanel({
  onError,
  privacy = DEFAULT_PRIVACY,
}: {
  onError: (e: unknown) => void;
  privacy?: ReportPrivacy;
}) {
  const [result, setResult] = useState<Trace | null>(null);
  const [raw, setRaw] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [queueStatus, setQueueStatus] = useState<ForensicsQueueStatus | null>(null);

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
    const file = extractUploadedFile(e.currentTarget);
    if (!file) return;

    setResult(null);
    setRaw(null);
    setSaved(false);

    if (!isValidImageFile(file)) {
      onError(new Error("Please upload a valid image file (JPEG, PNG, WebP, TIFF, or HEIC)."));
      return;
    }

    setBusy(true);
    setQueueStatus(null);

    try {
      const data = await uploadAndTraceFile(file, (qs) => setQueueStatus(qs));
      setRaw(data);
      setResult(normalize(data));
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
      setQueueStatus(null);
    }
  }

  async function save() {
    if (!result) return;
    const title = prompt("Name this report (optional)", result.analysis.file_name);
    if (title === null) return;
    setSaving(true);
    try {
      await api("/forensics/reports", {
        method: "POST",
        body: JSON.stringify({ report_id: result.analysis.report_id, title }),
      });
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
        <form className="row trace-upload-form" onSubmit={trace}>
          <input
            name="file"
            type="file"
            accept=".jpg,.jpeg,.png,.webp,.tiff,.tif,.bmp,.heic,.heif,.mpo,image/jpeg,image/png,image/webp,image/tiff,image/bmp,image/heic,image/heif"
            required
            style={{ flex: "1 1 auto", minWidth: 0 }}
          />
          <button disabled={busy} className="trace-submit-btn">
            {busy && <span className="trace-spinner-inline" aria-hidden="true" />}
            {busy ? "Analysing…" : "Trace"}
          </button>
        </form>
      </section>

      {busy && <TraceLoadingCard elapsed={elapsed} queueStatus={queueStatus} />}

      {result && (
        <TraceResult
          result={result}
          raw={raw}
          privacy={privacy}
          actions={
            saved ? (
              <Link href="/reports" className="button secondary small">
                Saved · open My reports
              </Link>
            ) : (
              <button className="small" onClick={save} disabled={saving}>
                {saving ? "Saving…" : "Save to My reports"}
              </button>
            )
          }
        />
      )}
    </>
  );
}
