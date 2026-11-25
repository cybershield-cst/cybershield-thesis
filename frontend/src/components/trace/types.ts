import { formatBytes, saveBlob } from "@/lib/api";
import { type ReportVariant } from "../TraceReport";

export type Provenance = {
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
  history?: {
    generator: string | null;
    title: string | null;
    signed_by: string | null;
    signed_at: string | null;
    actions: (string | null)[];
  }[];
} | null;

export type Exif = {
  present: boolean;
  fields: Record<string, string>;
  gps: boolean;
  tag_count: number;
  other_tags: string[];
};

export type Xmp = {
  present: boolean;
  fields: Record<string, string>;
  ai_opt_out: boolean;
};

export type Analysis = {
  report_id: string;
  analysed_at: string;
  analysed_by: string;
  file_name: string;
  sha256: string;
  resync_sizes_checked: number;
  // low_confidence: matched only after turning a legacy (pre-orientation-fix) reference
  tier4_deep_recovery?: { tier: string; mark_id: string; ecc_valid: boolean; low_confidence?: boolean } | null;
};

export type Registration = {
  attempted: boolean;
  matched?: boolean;
  candidates_checked?: number;
  layer?: string;
  inliers?: number;
  error?: boolean;
  transform?: {
    leak_scale: number | null;
    rotation_deg: number;
    mirrored: boolean;
    perspective: boolean;
    area_covered: number;
  };
};

export type Common = {
  analysis: Analysis;
  registration: Registration;
  file: { format: string; width: number; height: number; bytes: number };
  exif: Exif;
  xmp: Xmp;
  provenance: Provenance;
};

export type Redistribution = {
  via: string[];
  leaked_mark_id: string;
  leaked_delivered_at: string;
};

export type Trace =
  | (Common & { found: false; reason: string })
  | (Common & {
      found: true;
      mark_id: string | null;
      recipient_email: string;
      file_name: string;
      package_id?: string | null;
      downloaded_at: string;
      share_id: string | null;
      mode: "original" | "proof" | "vault_original";
      visual_only?: boolean;
      redistribution?: Redistribution;
    });

export type Section = "watermark" | "c2pa" | "exif" | "xmp";

export const fmtDate = (s: string) => new Date(s).toLocaleString();

export const ACTION_LABELS: Record<string, string> = {
  "c2pa.opened": "Opened from original",
  "c2pa.edited": "Edited",
  "c2pa.created": "Created",
};

export function describeChanges(t: NonNullable<Registration["transform"]>): string[] {
  const out: string[] = [];
  if (t.area_covered < 0.97) out.push(`cropped to ${Math.round(t.area_covered * 100)}% of the image`);
  if (t.leak_scale && Math.abs(t.leak_scale - 1) > 0.03) {
    out.push(`${t.leak_scale < 1 ? "shrunk" : "enlarged"} to ${Math.round(t.leak_scale * 100)}%`);
  }
  if (Math.abs(t.rotation_deg) >= 0.5) {
    out.push(`rotated ${Math.abs(t.rotation_deg).toFixed(Math.abs(t.rotation_deg) % 1 ? 1 : 0)}°`);
  }
  if (t.mirrored) out.push("mirrored");
  if (t.perspective) out.push("viewed at an angle (e.g. photo of a screen)");
  return out.length ? out : ["no geometric change"];
}

export const viaText = (d: Redistribution) => `re-shared by ${d.via.join(", then ")}`;

export type ForensicsQueueStatus = {
  queue_position?: number | null;
  estimated_wait_s?: number | null;
  status?: string;
};

export { Facts } from "./Facts";

export function normalize(r: Partial<Trace>): Trace {
  return {
    ...r,
    found: r.found ?? false,
    reason: "reason" in r ? r.reason : "",
    analysis: r.analysis ?? {
      report_id: "—",
      analysed_at: new Date().toISOString(),
      analysed_by: "—",
      file_name: "—",
      sha256: "—",
      resync_sizes_checked: 0,
    },
    file: r.file ?? { format: "?", width: 0, height: 0, bytes: 0 },
    registration: r.registration ?? { attempted: false },
    exif: { present: false, fields: {}, gps: false, tag_count: 0, other_tags: [], ...r.exif },
    xmp: { present: false, fields: {}, ai_opt_out: false, ...r.xmp },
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

export function reportName(r: Trace, kind: ReportVariant | "data") {
  const day = r.analysis.analysed_at.slice(0, 10);
  const base = r.analysis.file_name.replace(/\.[^.]+$/, "").replace(/[^\w.-]+/g, "_").slice(0, 60) || "image";
  const label = { simple: "trace-summary", full: "forensic-report", data: "trace-data" }[kind];
  return `${label}_${base}_${day}`;
}

export function exportJson(r: Trace, raw: unknown) {
  const blob = new Blob([JSON.stringify(raw, null, 2)], { type: "application/json" });
  saveBlob(blob, `${reportName(r, "data")}.json`);
}
