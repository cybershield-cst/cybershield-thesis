import type { Trace } from "@/components/TracePanel";

export const analysis = {
  report_id: "rep-1", analysed_at: "2026-01-02T10:00:00Z", analysed_by: "owner@x.com",
  file_name: "leak photo.jpg", sha256: "abc123", resync_sizes_checked: 3,
};

export const provenance = {
  state: "Valid", issues: [] as string[], checks_passed: ["c1", "c2"], generator: "CyberShield", generator_version: "1.0",
  title: "img.jpg", signed_by: "Issuer", signer_name: "Signer Co", algorithm: "es256", signed_at: "2026-01-01T00:00:00Z",
  actions: [{ action: "c2pa.opened", description: "from original" }, { action: "custom.act", description: null }],
  training_mining: { ai_training: "notAllowed", data_mining: "allowed" } as Record<string, string | null>,
  ingredients: [{ title: "parent.jpg", relationship: "parentOf" }, { title: null, relationship: null }],
  history: [{ generator: "Other", title: null, signed_by: "OtherCA", signed_at: "2025-01-01T00:00:00Z", actions: ["edited", null] }],
};

const common = {
  analysis,
  registration: { attempted: false },
  file: { format: "JPEG", width: 800, height: 600, bytes: 2048 },
  exif: { present: true, fields: { Make: "Canon" }, gps: true, tag_count: 5, other_tags: ["Lens"] },
  xmp: { present: true, fields: { Creator: "Ana", Rights: "© Ana" }, ai_opt_out: true },
  provenance,
};

export const found: Trace = {
  ...common, found: true, mark_id: "mark-1", recipient_email: "client@example.com", file_name: "orig.jpg",
  downloaded_at: "2026-01-01T12:00:00Z", share_id: "share-1", mode: "proof",
};

export const foundAligned: Trace = {
  ...found,
  mode: "original",
  registration: {
    attempted: true, matched: true, candidates_checked: 4, layer: "fine", inliers: 120,
    transform: { leak_scale: 0.5, rotation_deg: 90, mirrored: true, perspective: true, area_covered: 0.5 },
  },
  redistribution: { via: ["b@x.com", "c@y.com"], leaked_mark_id: "leak-mark", leaked_delivered_at: "2026-01-03T00:00:00Z" },
};

const deepTier = "Tier 4: Adobe TrustMark Deep Decoder (SIFT-Aligned";

export const foundDeep: Trace = {
  ...foundAligned,
  analysis: { ...analysis, tier4_deep_recovery: { tier: `${deepTier})`, mark_id: "mark-1", ecc_valid: true } },
};

// Tier 4 match found only after turning a legacy (pre-orientation-fix) reference image
export const foundLowConfidence: Trace = {
  ...foundAligned,
  analysis: {
    ...analysis,
    tier4_deep_recovery: { tier: `${deepTier}, legacy reference turned)`, mark_id: "mark-1", ecc_valid: true, low_confidence: true },
  },
};

export const notFound: Trace = {
  ...common, found: false, reason: "No mark detected",
  registration: { attempted: true, matched: false, candidates_checked: 7 },
  exif: { present: false, fields: {}, gps: false, tag_count: 0, other_tags: [] },
  xmp: { present: false, fields: {}, ai_opt_out: false },
  provenance: null,
};
