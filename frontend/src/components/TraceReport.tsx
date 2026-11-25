"use client";

import React from "react";
import { formatBytes } from "@/lib/api";
import { ArtShield } from "./Brand";
import { describeChanges, viaText, type Trace } from "./TracePanel";

export type ReportVariant = "simple" | "full";

export type TraceFound = Extract<Trace, { found: true }>;

/** What the shareable (simple) report reveals; set on the Profile page. */
export type ReportPrivacy = {
  report_recipient: "full" | "masked" | "hidden";
  report_show_file_name: boolean;
  report_show_analyst: boolean;
};

export const DEFAULT_PRIVACY: ReportPrivacy = { report_recipient: "masked", report_show_file_name: true, report_show_analyst: false };

function maskEmail(email: string) {
  const [name, domain] = email.split("@");
  return domain ? `${name.slice(0, 1)}***@${domain}` : "***";
}

const fmt = (s: string | null | undefined) => (s ? new Date(s).toLocaleString(undefined, { dateStyle: "long", timeStyle: "long" }) : "—");
const fmtShortDate = (s: string | null | undefined) => (s ? new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }).toUpperCase() : "—");

function SectionHead({ num, title, first = false }: { num: string; title: string; first?: boolean }) {
  return (
    <div className={`report-sec-head${first ? " first" : ""}`}>
      <span className="report-sec-num" aria-hidden="true">{num}</span>
      <h2>{title}</h2>
    </div>
  );
}

function Rows({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <div className="report-card">
      <table className="report-table">
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}><th>{k}</th><td>{v === null || v === undefined || v === "" ? "—" : v}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** " It was then re-shared by …; this file comes from one of those later deliveries." */
function reshareText(r: Trace): string {
  if (!r.found || !r.redistribution) {
    return "";
  }
  return ` That delivery was then ${viaText(r.redistribution)}; this file comes from one of those later deliveries (${fmt(r.redistribution.leaked_delivered_at)}).`;
}

type DeepRecovery = NonNullable<Trace["analysis"]["tier4_deep_recovery"]>;

// A low-confidence tier 4 match (found only after turning an older reference image) is
// not proof on its own, so it must not be described as surviving AI inpainting.
function deepDetectionMethod(d: DeepRecovery): string {
  return d.low_confidence
    ? "Deep Semantic Neural Layer (low confidence)"
    : "Deep Semantic Neural Layer (survived AI inpainting)";
}

function deepReadMethod(d: DeepRecovery): string {
  if (d.low_confidence) return `${d.tier ?? "Tier 4: Deep Semantic Decoder (Adobe TrustMark)"} (low confidence)`;
  return d.tier ?? "Tier 4: Deep Semantic Decoder (Adobe TrustMark, survived AI inpainting)";
}

function isLowConfidence(r: Trace): boolean {
  return Boolean(r.found && r.analysis.tier4_deep_recovery?.low_confidence);
}

// "hit" for a definitive match, "warn" for a low-confidence one, nothing for no match
function verdictClass(r: Trace): string {
  if (!r.found) return "";
  return isLowConfidence(r) ? "warn" : "hit";
}

function verdictEyebrow(r: Trace): string {
  if (!r.found) return "No match found";
  if (isVaultMatch(r)) return "Vault original match";
  return isLowConfidence(r) ? "Possible leak source (low confidence)" : "Match found";
}

// The delivery verdict: definitive, or hedged for a low-confidence match
function copyVerdict(r: Extract<Trace, { found: true }>, toText: string, fileText: string): string {
  const what = `delivered${toText} on ${fmt(r.downloaded_at)} (${r.mode === "proof" ? "proof" : "original"}${fileText})`;
  return isLowConfidence(r)
    ? `This file may be a copy ${what} (low confidence: confirm another way).${reshareText(r)}`
    : `This file is a copy ${what}.${reshareText(r)}`;
}

function isVaultMatch(r: Trace): boolean {
  if (!r.found) return false;
  return Boolean(r.visual_only || r.mode === "vault_original");
}

function verdictText(r: Trace) {
  if (!r.found) {
    return "No CyberShield forensic watermark belonging to this account was found in this file.";
  }
  if (isVaultMatch(r)) {
    return `This file visually matches your vault original “${r.file_name}” via geometric feature alignment (unwatermarked original).`;
  }
  return copyVerdict(r, ` to ${r.recipient_email}`, ` of “${r.file_name}”`);
}

function resolveHeaderTitle(r: Trace): string {
  if (!r.found) return "No match found";
  if (isVaultMatch(r)) return "Matched vault original";
  if (isLowConfidence(r)) return "Possible leak source (low confidence)";
  return "Leak traced to recipient";
}

function hasMatchedTransform(r: Trace): boolean {
  return Boolean(r.found && r.registration.matched && r.registration.transform);
}

function alterations(r: Trace): string {
  if (hasMatchedTransform(r)) {
    return describeChanges(r.registration.transform!).join("; ");
  }
  if (r.found) {
    return "None that affect the watermark (read directly; re-saving, compression or resizing is possible)";
  }
  return "—";
}

function hasRestrictedMining(provenance: Trace["provenance"]): boolean {
  return Boolean(provenance && Object.values(provenance.training_mining).includes("notAllowed"));
}

function rightsSummary(r: Trace): string {
  const parts: string[] = [];
  const x = r.xmp.fields;
  if (x.Creator) parts.push(`Creator: ${x.Creator}`);
  if (x.Rights) parts.push(x.Rights);

  const reserved = Boolean(r.xmp.ai_opt_out || hasRestrictedMining(r.provenance));
  if (parts.length === 0 && !reserved) {
    return "No rights or AI opt-out information remains in this file (it may have been stripped).";
  }
  if (reserved) {
    parts.push("AI training / text-and-data-mining rights reserved.");
  }
  return parts.join(" ");
}

function CoverHeader({
  r,
  variant,
  lead,
  indexItems,
  leadIsVerdict = false,
}: {
  r: Trace;
  variant: ReportVariant;
  lead: React.ReactNode;
  indexItems: [string, string][];
  leadIsVerdict?: boolean;
}) {
  const headerTitle = resolveHeaderTitle(r);
  const topLabel = variant === "simple" ? "Trace summary" : "Forensic trace report";

  return (
    <header className={`report-cover ${variant === "simple" ? "compact" : "full-page full-cover-page"}`}>
      <ArtShield className="cover-shield" />
      <div className="cover-top">
        <div className="cover-top-meta">{topLabel}</div>
        <div className="cover-top-meta">Report {r.analysis.report_id} · {fmtShortDate(r.analysis.analysed_at)}</div>
      </div>
      <div className="cover-center">
        <div className="cover-eyebrow">Forensic Audit &amp; Verification</div>
        <h1>{headerTitle}</h1>
        <p className={leadIsVerdict ? `cover-lead report-verdict ${verdictClass(r)}` : "cover-lead"}>{lead}</p>
      </div>
      <div className="cover-index">
        {indexItems.map(([num, label]) => (
          <div className="cover-index-item" key={num}>
            <span className="cover-index-num">{num}</span>
            <span className="cover-index-label">{label}</span>
          </div>
        ))}
      </div>
    </header>
  );
}

function Footer({ r }: { r: Trace }) {
  return (
    <footer className="report-foot">
      <span>Report: {r.analysis.report_id}</span>
      <span>SHA-256 of the analysed image (not of this PDF): {r.analysis.sha256}</span>
    </footer>
  );
}

function resolveRecipientDisplay(r: Trace, privacy: ReportPrivacy): string | null {
  if (!r.found || isVaultMatch(r)) return null;
  if (privacy.report_recipient === "full") return r.recipient_email;
  if (privacy.report_recipient === "masked") return maskEmail(r.recipient_email);
  return null;
}

function buildSimpleVerdict(r: Trace, recipient: string | null, fileName: string | null): string {
  if (r.found && isVaultMatch(r)) {
    return `This file visually matches your vault original “${r.file_name}” via geometric feature alignment (unwatermarked original).`;
  }
  if (r.found) {
    const toText = recipient ? ` to ${recipient}` : " to a specific recipient";
    const fileText = fileName ? ` of “${fileName}”` : "";
    return copyVerdict(r, toText, fileText);
  }
  return verdictText(r);
}

function buildSimpleKeyFacts(r: Trace, recipient: string | null, fileName: string | null, privacy: ReportPrivacy): [string, React.ReactNode][] {
  if (r.found && isVaultMatch(r)) {
    return [
      ["Matched file", r.file_name],
      ["Source", "Direct vault original (unwatermarked)"],
      ["Changes detected", alterations(r)],
    ];
  }
  if (r.found) {
    const modeLabel = r.mode === "proof" ? "a proof (reduced size, visibly marked)" : "the full original";
    return [
      [
        "Recipient",
        recipient ? (
          <>
            <b>{recipient}</b>
            {privacy.report_recipient === "masked" && <span className="r-badge info" style={{ marginLeft: 8 }}>Privacy-masked</span>}
          </>
        ) : (
          "Identified; withheld in this summary"
        ),
      ],
      ...(fileName ? [["Original file", fileName]] as [string, React.ReactNode][] : []),
      ["Delivered", `${fmt(r.downloaded_at)} as ${modeLabel}`],
      ["Changes made to the copy", alterations(r)],
      ...(r.analysis.tier4_deep_recovery ? [["Detection method", deepDetectionMethod(r.analysis.tier4_deep_recovery)]] as [string, React.ReactNode][] : []),
    ];
  }
  return [["Result", r.reason]];
}

function buildSimpleSummary(r: Trace, isVault: boolean): string {
  if (!r.found) {
    return "Every copy shared through CyberShield carries an invisible identifier unique to its recipient. None matching this account's deliveries was found in this file.";
  }
  if (isVault) {
    return "This image was matched against an unwatermarked reference in your vault via geometric feature alignment.";
  }
  if (r.analysis.tier4_deep_recovery?.low_confidence) {
    return "Every copy shared through CyberShield carries an invisible identifier unique to its recipient. An identifier matching the delivery above was recovered only after turning an older reference image, so this match is low confidence and should be confirmed another way.";
  }
  if (r.analysis.tier4_deep_recovery) {
    return "Every copy shared through CyberShield carries an invisible identifier unique to its recipient. The identifier recovered from this file matches the delivery above in the sender's records, having successfully survived generative AI inpainting.";
  }
  return "Every copy shared through CyberShield carries an invisible identifier unique to its recipient. The identifier recovered from this file matches the delivery above in the sender's records.";
}

function formatSimpleFileExamined(r: Trace, showFileName: boolean): string {
  const prefix = showFileName ? `${r.analysis.file_name} · ` : "";
  return `${prefix}${r.file.format} · ${r.file.width} × ${r.file.height} px · ${formatBytes(r.file.bytes)}`;
}

function SimpleReport({ r, privacy }: { r: Trace; privacy: ReportPrivacy }) {
  const a = r.analysis;
  const isVault = isVaultMatch(r);
  const recipient = resolveRecipientDisplay(r, privacy);
  const fileName = r.found && privacy.report_show_file_name ? r.file_name : null;
  const checkedAt = privacy.report_show_analyst ? `${a.analysed_by} · ${fmt(a.analysed_at)}` : fmt(a.analysed_at);

  return (
    <>
      <CoverHeader
        r={r}
        variant="simple"
        lead={buildSimpleVerdict(r, recipient, fileName)}
        leadIsVerdict
        indexItems={[
          ["01", r.found ? "Recipient match" : "Trace outcome"],
          ["02", "Delivery record"],
          ["03", "Alterations & method"],
          ["04", "Evidence SHA-256"],
        ]}
      />
      <div className="report-body">
        <SectionHead num="01" title="Key facts" first />
        <Rows rows={[
          ...buildSimpleKeyFacts(r, recipient, fileName, privacy),
          ["File examined", formatSimpleFileExamined(r, privacy.report_show_file_name)],
          ["Analysed image fingerprint (SHA-256)", <code key="h">{a.sha256}</code>],
          ["Rights", rightsSummary(r)],
          ["Checked", checkedAt],
        ]} />

        <div className="report-note">
          {buildSimpleSummary(r, isVault)}{" "}
          A full forensic report with technical details is available from the sender on request. The fingerprint above
          identifies the exact file examined.
        </div>
        <Footer r={r} />
      </div>
    </>
  );
}

function formatC2paSummary(p: Trace["provenance"]): React.ReactNode {
  if (!p) return "Not present";
  const untrusted = p.issues.length > 0 && p.issues.every((i) => i === "signingCredential.untrusted");
  const tone = p.state === "Valid" ? "ready" : "warn";
  return (
    <>
      <span className={`r-badge ${tone}`} style={{ marginRight: 8 }}>{p.state}</span>
      {p.state}{untrusted ? " (development certificate)" : ""}
    </>
  );
}

function formatExifSummary(exif: Trace["exif"]): React.ReactNode {
  if (!exif.present) return "Not present";
  return (
    <>
      <span className={`r-badge ${exif.gps ? "warn" : "info"}`} style={{ marginRight: 8 }}>
        {exif.gps ? "GPS present" : "Present"}
      </span>
      {`Present${exif.gps ? ", includes GPS location" : ", no GPS"}`}
    </>
  );
}

function formatXmpSummary(xmp: Trace["xmp"]): React.ReactNode {
  if (!xmp.present) return "Not present";
  return (
    <>
      <span className={`r-badge ${xmp.ai_opt_out ? "ready" : "info"}`} style={{ marginRight: 8 }}>
        {xmp.ai_opt_out ? "Protected" : "Present"}
      </span>
      {xmp.ai_opt_out ? "Present, AI training reserved" : "Present, no AI opt-out"}
    </>
  );
}

function formatWatermarkSummary(r: Trace, isVault: boolean): React.ReactNode {
  if (!r.found) return "No match";
  if (isVault) return "Unwatermarked copy";
  return (
    <>
      <span className={`r-badge ${isLowConfidence(r) ? "warn" : "leak"}`} style={{ marginRight: 8 }}>
        {isLowConfidence(r) ? "Low confidence" : "Match"}
      </span>
      {`Match: ${r.recipient_email}`}
    </>
  );
}

function FindingsSummarySection({ r }: { r: Trace }) {
  const isVault = isVaultMatch(r);
  const watermarkText = formatWatermarkSummary(r, isVault);
  const vaultMatchText = r.found && isVault ? `Matched vault file: ${r.file_name} (${r.registration.inliers ?? 0} inliers)` : "—";

  return (
    <>
      <SectionHead num="01" title="Summary of findings" />
      <Rows rows={[
        ["Forensic watermark", watermarkText],
        ["Vault original match", vaultMatchText],
        ["Geometric alterations", alterations(r)],
        ["Content Credentials (C2PA)", formatC2paSummary(r.provenance)],
        ["EXIF", formatExifSummary(r.exif)],
        ["XMP rights", formatXmpSummary(r.xmp)],
      ]} />
    </>
  );
}

function FileExaminedSection({ r }: { r: Trace }) {
  const a = r.analysis;
  return (
    <>
      <SectionHead num="02" title="File examined" />
      <Rows rows={[
        ["File name (as uploaded)", a.file_name],
        ["SHA-256", <code key="h">{a.sha256}</code>],
        ["Format", r.file.format],
        ["Dimensions", `${r.file.width} × ${r.file.height} px`],
        ["Size", `${formatBytes(r.file.bytes)} (${r.file.bytes.toLocaleString()} bytes)`],
      ]} />
    </>
  );
}

function VaultMatchRows({ r }: { r: TraceFound }) {
  return (
    <Rows rows={[
      ["Result", "Matched to vault original via feature alignment (unwatermarked copy)"],
      ["Original file in vault", r.file_name],
      ["Matching points (SIFT)", `${r.registration.inliers ?? 0} geometric inliers`],
      ["Geometric transformation", alterations(r)],
      ["Watermark detected", "None (image originated directly from unwatermarked vault original)"],
    ]} />
  );
}

function DeliveryMatchRows({ r }: { r: TraceFound }) {
  const a = r.analysis;
  const reg = r.registration;

  const readMethod = a.tier4_deep_recovery
    ? deepReadMethod(a.tier4_deep_recovery)
    : reg.matched
    ? "Non-blind: geometric registration against the original, then decoding"
    : "Blind: decoded directly (with resize resynchronisation if needed)";

  const layerDecoded = a.tier4_deep_recovery?.low_confidence
    ? "Deep Semantic Neural Layer (low confidence: matched only after turning an older reference image)"
    : a.tier4_deep_recovery
    ? "Deep Semantic Neural Layer (BCH_SUPER ECC Valid, ≤8 bit-flips corrected)"
    : reg.matched
    ? reg.layer
    : "fine or coarse (direct)";

  return (
    <Rows rows={[
      ["Result", "Match found in the sender's delivery records"],
      ["Recipient", <b key="rec">{r.recipient_email}</b>],
      ["Original file", r.file_name],
      ["Delivered as", r.mode === "proof" ? "Proof (reduced size, visibly marked)" : "Original"],
      ["Downloaded", fmt(r.downloaded_at)],
      ["Mark ID", <code key="m">{r.mark_id}</code>],
      ["Share ID", <code key="s">{r.share_id}</code>],
      ...(r.redistribution
        ? [
            ["Re-shared by (custody chain)", r.redistribution.via.join(" → ")],
            ["Mark read from this file", <code key="l">{r.redistribution.leaked_mark_id}</code>],
            ["Leaked copy delivered", fmt(r.redistribution.leaked_delivered_at)],
          ] as [string, React.ReactNode][]
        : []),
      ["Read method", readMethod],
      ["Watermark layer decoded", layerDecoded],
    ]} />
  );
}

function WatermarkDetailsSection({ r }: { r: Trace }) {
  if (!r.found) {
    return (
      <Rows rows={[
        ["Result", "No identifier matching this account's deliveries"],
        ["Detail", r.reason],
        ["Delivered sizes checked (resize)", r.analysis.resync_sizes_checked],
        ["Originals compared (registration)", r.registration.attempted ? r.registration.candidates_checked ?? 0 : "Not needed"],
      ]} />
    );
  }

  if (isVaultMatch(r)) {
    return <VaultMatchRows r={r} />;
  }

  return <DeliveryMatchRows r={r} />;
}

function GeometricRegistrationSection({ reg }: { reg: Trace["registration"] }) {
  if (!reg.attempted) return null;
  const t = reg.transform;
  const outcomeText = reg.error ? "Error during registration" : reg.matched ? "Aligned and decoded" : "No original matched";
  const outcomeNode = reg.matched ? <span className="r-badge ready">{outcomeText}</span> : outcomeText;

  return (
    <>
      <h3>Geometric registration</h3>
      <Rows rows={[
        ["Attempted", "Yes (direct decoding did not succeed)"],
        ["Originals screened", reg.candidates_checked ?? 0],
        ["Outcome", outcomeNode],
        ...(t
          ? ([
              ["Matching feature points (RANSAC inliers)", reg.inliers],
              ["Scale (copy px per original px)", t.leak_scale ?? "—"],
              ["Rotation angle", `${t.rotation_deg}°`],
              ["Mirrored", t.mirrored ? "Yes" : "No"],
              ["Perspective distortion", t.perspective ? "Yes" : "No"],
              ["Area of original present", `${Math.round(t.area_covered * 100)}%`],
            ] as [string, React.ReactNode][])
          : []),
      ]} />
    </>
  );
}

function C2paHistorySubSection({ history }: { history?: NonNullable<Trace["provenance"]>["history"] }) {
  if (!history || history.length === 0) return null;
  return (
    <>
      <h3>Earlier Content Credentials (parent manifests)</h3>
      <ol className="report-list">
        {history.map((h, i) => (
          <li key={i}>{h.generator ?? "Unknown"}{h.signed_by ? `, signed by ${h.signed_by}` : ""}{h.signed_at ? `, ${fmt(h.signed_at)}` : ""}
            {h.actions.filter(Boolean).length ? ` — ${h.actions.filter(Boolean).join("; ")}` : ""}</li>
        ))}
      </ol>
    </>
  );
}

function C2paReportSection({ p }: { p: Trace["provenance"] }) {
  if (!p) {
    return (
      <p className="report-empty-box">
        No C2PA manifest present. Re-saving, editing or uploading to most platforms removes it; its absence does not
        affect the watermark result.
      </p>
    );
  }

  const onlyUntrusted = p.issues.length > 0 && p.issues.every((i) => i === "signingCredential.untrusted");
  const trustText = onlyUntrusted ? "Signature valid; signing certificate not on the public C2PA trust list" : p.issues.length ? p.issues.join(", ") : "No issues";

  return (
    <>
      <Rows rows={[
        ["Validation state", p.state],
        ["Trust", trustText],
        ["Claim generator", [p.generator, p.generator_version].filter(Boolean).join(" ")],
        ["Signer", p.signer_name ?? p.signed_by],
        ["Issuer", p.signed_by],
        ["Algorithm", p.algorithm],
        ["Signed", fmt(p.signed_at)],
        ["Title", p.title],
      ]} />
      {p.actions.length > 0 && (
        <>
          <h3>Recorded history</h3>
          <ol className="report-list">
            {p.actions.map((x, i) => <li key={i}><code>{x.action}</code>{x.description ? ` — ${x.description}` : ""}</li>)}
          </ol>
        </>
      )}
      <C2paHistorySubSection history={p.history} />
      {p.ingredients.length > 0 && (
        <>
          <h3>Ingredients</h3>
          <ul className="report-list">
            {p.ingredients.map((g, i) => <li key={i}>{g.title ?? "untitled"} ({g.relationship ?? "—"}), bound by hash only</li>)}
          </ul>
        </>
      )}
      {Object.keys(p.training_mining).length > 0 && (
        <>
          <h3>AI training &amp; data mining</h3>
          <Rows rows={Object.entries(p.training_mining).map(([k, v]) => [k.replaceAll("_", " "), v === "notAllowed" ? "Not allowed" : v])} />
        </>
      )}
      <h3>Validation checks</h3>
      <ul className="report-list report-codes">
        {p.checks_passed.map((c, i) => <li key={`ok${i}`}><span className="check-ok">✓</span> <code>{c}</code></li>)}
        {p.issues.map((c, i) => <li key={`no${i}`}><span className="check-no">✗</span> <code>{c}</code></li>)}
      </ul>
    </>
  );
}

function MetadataReportSections({ r }: { r: Trace }) {
  return (
    <>
      <SectionHead num="05" title="EXIF metadata" />
      {r.exif.present ? (
        <Rows rows={[
          ["GPS location", r.exif.gps ? <span key="g" className="r-badge warn">PRESENT — the file reveals a location</span> : "None"],
          ["Tag count", r.exif.tag_count],
          ...Object.entries(r.exif.fields) as [string, string][],
          ...(r.exif.other_tags.length ? [["Other tags", r.exif.other_tags.join(", ")] as [string, string]] : []),
        ]} />
      ) : <p className="report-empty-box">No EXIF metadata present.</p>}

      <SectionHead num="06" title="XMP rights metadata" />
      {r.xmp.present ? (
        <Rows rows={[
          ["AI training / TDM", r.xmp.ai_opt_out ? "Reserved (opt-out present)" : "No opt-out found"],
          ...Object.entries(r.xmp.fields) as [string, string][],
        ]} />
      ) : <p className="report-empty-box">No XMP metadata present.</p>}
    </>
  );
}

function CustodyMethodSections({ a }: { a: Trace["analysis"] }) {
  return (
    <>
      <SectionHead num="07" title="Chain of custody and reproducibility" />
      <Rows rows={[
        ["Report ID", <code key="r">{a.report_id}</code>],
        ["Analysis performed", `${fmt(a.analysed_at)} (server time)`],
        ["Performed by (account)", a.analysed_by],
        ["Evidence image SHA-256", <code key="h2">{a.sha256}</code>],
        ["Evidence retained by service", "No. The uploaded file is held in temporary storage only during analysis, then deleted"],
        ["Delivery record source", "The sender's watermark log (mark ID → recipient, share, time, delivered size)"],
      ]} />
      <div className="report-note">
        To confirm this report refers to a given image, compute the <b>image&apos;s</b> SHA-256 (not this PDF&apos;s, which
        changes each time it is printed) and compare it with the value above, e.g.
        Windows PowerShell <code>Get-FileHash -Algorithm SHA256 &lt;file&gt;</code>, macOS/Linux{" "}
        <code>shasum -a 256 &lt;file&gt;</code>. Keep the original evidence file unchanged; any modification changes the fingerprint.
      </div>

      <SectionHead num="08" title="Method and limitations" />
      <div className="method-grid">
        <div className="method-card">
          <div className="method-card-title">Forensic watermark</div>
          <p>
            Every watermarked copy delivered receives a multi-tiered forensic signature: a Deep Semantic Neural Watermark
            (Adobe TrustMark ONNX INT8 with BCH_SUPER ECC) engineered to persist through diffusion re-synthesis and
            inpainting, paired with a spatial and frequency cascade embedding a 112-bit payload (64-bit recipient
            identifier, 16-bit CRC checksum, and 32-bit Reed-Solomon forward error correction) into luminance across
            full-resolution 8×8 (fine) and downscaled 8×8 (coarse) DCT blocks with perceptual masking. Decoding keys are
            cryptographically derived and never stored in client copies.
          </p>
        </div>
        <div className="method-card">
          <div className="method-card-title">Multi-stage decoding</div>
          <p>
            The file is evaluated through a multi-stage recovery pipeline: (1) direct blind extraction and multi-scale
            resynchronisation to test all delivered resolutions; (2) geometric registration against vault originals via
            OpenCV SIFT feature matching with RANSAC homography estimation to reverse cropping, rotation, scaling,
            mirroring, and perspective skew; (3) blind deep semantic neural decoding; and (4) SIFT-aligned deep neural
            decoding on unwarped patches. A delivery match is confirmed only when recovered payloads pass cyclic
            redundancy or BCH error correction and resolve strictly to the sender&apos;s authenticated delivery logs.
          </p>
        </div>
        <div className="method-card dashed">
          <div className="method-card-title">Limitations</div>
          <p>
            Extreme crops reducing the image below viable feature counts, extreme downscaling, or complete structural
            destruction may prevent recovery; a &ldquo;no match&rdquo; result is therefore not proof that a file is
            unrelated. C2PA Content Credentials and EXIF/XMP metadata are reported as found; because metadata is commonly
            stripped by social networks and messaging platforms, its absence does not affect forensic pixel watermark
            validation.
          </p>
        </div>
      </div>
    </>
  );
}

function fullCoverLead(r: Trace): React.ReactNode {
  if (!r.found) {
    return (
      <>
        Complete evidentiary log for <b>{r.analysis.file_name}</b> — watermark search, geometric alignment screening,
        Content Credentials, and metadata inspection.
      </>
    );
  }
  return (
    <>
      Complete evidentiary log for <b>{r.file_name}</b> — watermark recovery, geometric registration, Content Credentials,
      metadata, and chain of custody.
    </>
  );
}

function FullReport({ r }: { r: Trace }) {
  return (
    <>
      <CoverHeader
        r={r}
        variant="full"
        lead={fullCoverLead(r)}
        indexItems={[
          ["01", "Summary"],
          ["02", "File examined"],
          ["03", "Watermark"],
          ["04", "C2PA"],
          ["05", "EXIF & XMP"],
          ["06", "Custody & raw"],
        ]}
      />
      <div className="report-body">
        <div className="report-running-head">
          <span>Forensic trace report · Evidence log</span>
          <span>Report {r.analysis.report_id}</span>
        </div>

        <section className={`report-verdict ${verdictClass(r)}`}>
          <div className="report-verdict-eyebrow">{verdictEyebrow(r)}</div>
          <div className="report-verdict-text">{verdictText(r)}</div>
        </section>

        <FindingsSummarySection r={r} />
        <FileExaminedSection r={r} />

        <SectionHead num="03" title="Forensic watermark & matching" />
        <WatermarkDetailsSection r={r} />
        <GeometricRegistrationSection reg={r.registration} />

        <SectionHead num="04" title="Content Credentials (C2PA)" />
        <C2paReportSection p={r.provenance} />

        <MetadataReportSections r={r} />
        <CustodyMethodSections a={r.analysis} />

        <SectionHead num="A" title="Appendix A. Raw analysis data" />
        <pre className="report-raw">{JSON.stringify(r, null, 2)}</pre>
        <Footer r={r} />
      </div>
    </>
  );
}

/** Print-only trace report (browser "Save as PDF"). */
export default function TraceReport({ r, variant, privacy = DEFAULT_PRIVACY }: {
  r: Trace; variant: ReportVariant; privacy?: ReportPrivacy;
}) {
  return (
    <article className={`trace-report print-only ${variant === "simple" ? "simple-sheet" : "full-sheet"}`} aria-hidden="true">
      {variant === "simple" ? <SimpleReport r={r} privacy={privacy} /> : <FullReport r={r} />}
    </article>
  );
}
