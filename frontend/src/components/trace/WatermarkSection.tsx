import React from "react";
import { describeChanges, Facts, fmtDate, viaText, type Trace } from "./types";

function NoMatchWatermark({ r }: { r: Extract<Trace, { found: false }> }) {
  const reg = r.registration;
  const alignmentText = reg.error
    ? "Alignment against your originals failed with an error."
    : `Also compared against ${reg.candidates_checked ?? 0} of your delivered originals, to catch cropped, rotated or mirrored copies: no match.`;

  return (
    <>
      <h3>No match</h3>
      <p className="muted">{r.reason}</p>
      {reg.attempted && <p className="muted small-print">{alignmentText}</p>}
    </>
  );
}

function VaultMatchWatermark({ r }: { r: Extract<Trace, { found: true }> }) {
  const reg = r.registration;
  const recovered = Boolean(reg.matched && reg.transform);

  const factsList: [string, React.ReactNode][] = [
    ["Matched file", r.file_name],
    ["Source", "Direct vault original (unwatermarked)"],
    ["Matching points (SIFT)", `${reg.inliers ?? 0} inliers`],
  ];
  if (recovered && reg.transform) {
    factsList.push(["Changes detected", describeChanges(reg.transform).join(" · ")]);
  }

  return (
    <>
      <div className="callout alert">
        <span className="eyebrow">Visual match found</span>
        <p style={{ margin: 0 }}>
          This image visually matches your vault original <b>{r.file_name}</b> ({reg.inliers ?? 0} feature alignment points).
        </p>
        <p className="muted small-print" style={{ margin: "8px 0 0" }}>
          No delivery watermark was found in the pixels (indicating this copy originated directly from your unwatermarked vault upload or was acquired prior to watermarked delivery).
        </p>
      </div>
      <Facts rows={factsList} />
    </>
  );
}

function DeliveredMatchCallout({
  r,
  isDeep,
}: {
  r: Extract<Trace, { found: true }>;
  isDeep: boolean;
}) {
  return (
    <div className={`callout alert ${isDeep ? "deep-recovery" : ""}`}>
      <span className="eyebrow">{isDeep ? "AI-Resistant Deep Neural Match" : "Match found"}</span>
      <p style={{ margin: 0 }}>
        This {r.mode === "proof" ? "proof" : "copy"} of <b>{r.file_name}</b> was delivered to{" "}
        <b>{r.recipient_email}</b> on {fmtDate(r.downloaded_at)}.
      </p>
      {isDeep && (
        <p style={{ margin: "8px 0 0", color: "var(--accent-text, #4f46e5)", fontWeight: 500 }}>
          ⚡ Watermark survived generative AI removal / inpainting. Recovered via {r.analysis.tier4_deep_recovery?.tier ?? "Deep Semantic Neural Layer"} (BCH_SUPER error correction).
        </p>
      )}
      {r.redistribution && (
        <p style={{ margin: "8px 0 0" }}>
          The leaked copy was not yours directly: your delivery was {viaText(r.redistribution)}, and this file
          came from one of those later deliveries ({fmtDate(r.redistribution.leaked_delivered_at)}). Their
          recipients aren&apos;t shown to you; that account can trace it to its client.
        </p>
      )}
    </div>
  );
}

function getWatermarkExplanation(isDeep: boolean, recovered: boolean, inliers?: number): string {
  if (isDeep) {
    return "The mark was recovered using deep neural feature extraction (Adobe TrustMark ONNX), proving ownership even though spatial and frequency layers were degraded by AI inpainting tools.";
  }
  if (recovered) {
    return `The leak had been altered, so it was matched to your original (${inliers} matching points), put back into place, and then read.`;
  }
  return "The invisible watermark is embedded across multi-frequency DCT blocks with 112-bit Reed-Solomon + CRC error correction, surviving re-saving, compression and resizing even when metadata is stripped.";
}

function buildDeliveredMatchRows(
  r: Extract<Trace, { found: true }>,
  howRead: string,
  recovered: boolean,
  isDeep: boolean
): [string, React.ReactNode][] {
  const rows: [string, React.ReactNode][] = [
    ["Recipient", r.recipient_email],
    ["File", r.file_name],
    ["Delivered as", r.mode === "proof" ? "Proof (visibly marked)" : "Original"],
    ["Downloaded", fmtDate(r.downloaded_at)],
    ["Mark ID", <code key="m">{r.mark_id}</code>],
  ];

  if (r.redistribution) {
    rows.push(["Re-shared by", r.redistribution.via.join(" → ")]);
    rows.push(["Mark in the leak", <code key="l">{r.redistribution.leaked_mark_id}</code>]);
  }

  rows.push(["How it was read", howRead]);
  if (recovered && r.registration.transform) {
    rows.push(["Changes undone", describeChanges(r.registration.transform).join(" · ")]);
  }
  if (isDeep) {
    rows.push(["Neural ECC Status", "BCH_SUPER Valid (up to 8 bit flips corrected)"]);
  }
  return rows;
}

function DeliveredMatchWatermark({ r }: { r: Extract<Trace, { found: true }> }) {
  const reg = r.registration;
  const isDeep = Boolean(r.analysis?.tier4_deep_recovery);
  const recovered = Boolean(reg.matched && reg.transform);

  const howRead = isDeep
    ? (r.analysis.tier4_deep_recovery?.tier ?? "Tier 4: Deep Semantic Neural Decoder")
    : recovered
    ? "Aligned against your original first"
    : "Read directly";

  const rows = buildDeliveredMatchRows(r, howRead, recovered, isDeep);

  return (
    <>
      <DeliveredMatchCallout r={r} isDeep={isDeep} />
      <Facts rows={rows} />
      <p className="muted small-print">{getWatermarkExplanation(isDeep, recovered, reg.inliers)}</p>
    </>
  );
}

export function WatermarkSection({ r }: { r: Trace }) {
  if (!r.found) {
    return <NoMatchWatermark r={r} />;
  }
  if (r.visual_only || r.mode === "vault_original") {
    return <VaultMatchWatermark r={r} />;
  }
  return <DeliveredMatchWatermark r={r} />;
}
