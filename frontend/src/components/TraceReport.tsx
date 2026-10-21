"use client";

import { formatBytes } from "@/lib/api";
import { describeChanges, viaText, type Trace } from "./TracePanel";

export type ReportVariant = "simple" | "full";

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

function Rows({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <table className="report-table">
      <tbody>
        {rows.map(([k, v]) => (
          <tr key={k}><th>{k}</th><td>{v === null || v === undefined || v === "" ? "—" : v}</td></tr>
        ))}
      </tbody>
    </table>
  );
}

/** " It was then re-shared by …; this file comes from one of those later deliveries." */
function reshareText(r: Trace): string {
  return r.found && r.redistribution
    ? ` That delivery was then ${viaText(r.redistribution)}; this file comes from one of those later deliveries (${fmt(r.redistribution.leaked_delivered_at)}).`
    : "";
}

function verdictText(r: Trace) {
  if (!r.found) {
    return "No CyberShield forensic watermark belonging to this account was found in this file.";
  }
  if (r.visual_only || r.mode === "vault_original") {
    return `This file visually matches your vault original “${r.file_name}” via geometric feature alignment (unwatermarked original).`;
  }
  return `This file is a copy delivered to ${r.recipient_email} on ${fmt(r.downloaded_at)} (${r.mode === "proof" ? "proof" : "original"} of “${r.file_name}”).${reshareText(r)}`;
}

function alterations(r: Trace): string {
  if (r.found && r.registration.matched && r.registration.transform) return describeChanges(r.registration.transform).join("; ");
  if (r.found) return "None that affect the watermark (read directly; re-saving, compression or resizing is possible)";
  return "—";
}

function rightsSummary(r: Trace): string {
  const parts: string[] = [];
  const x = r.xmp.fields;
  if (x.Creator) parts.push(`Creator: ${x.Creator}`);
  if (x.Rights) parts.push(x.Rights);
  const c2paNo = r.provenance && Object.values(r.provenance.training_mining).includes("notAllowed");
  if (!parts.length && !r.xmp.ai_opt_out && !c2paNo) return "No rights or AI opt-out information remains in this file (it may have been stripped).";
  if (r.xmp.ai_opt_out || c2paNo) parts.push("AI training / text-and-data-mining rights reserved.");
  return parts.join(" ");
}

function Header({ r, title }: { r: Trace; title: string }) {
  const headerTitle = r.found
    ? (r.visual_only || r.mode === "vault_original" ? "Matched vault original" : "Leak traced to recipient")
    : "No match found";
  return (
    <header className="report-head">
      <div>
        <div className="report-kicker">CyberShield · {title}</div>
        <h1>{headerTitle}</h1>
      </div>
      <div className="report-id">
        <div>Report {r.analysis.report_id}</div>
        <div>{fmt(r.analysis.analysed_at)}</div>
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

/** One page: the conclusion and the facts someone acting on it needs, minus
 *  whatever the owner chose not to share (Profile → Shareable trace report). */
function SimpleReport({ r, privacy }: { r: Trace; privacy: ReportPrivacy }) {
  const a = r.analysis;
  const isVault = r.found && (r.visual_only || r.mode === "vault_original");
  const recipient = r.found && !isVault
    ? privacy.report_recipient === "full" ? r.recipient_email
      : privacy.report_recipient === "masked" ? maskEmail(r.recipient_email) : null
    : null;
  const fileName = r.found && privacy.report_show_file_name ? r.file_name : null;
  const verdict = isVault
    ? `This file visually matches your vault original “${r.file_name}” via geometric feature alignment (unwatermarked original).`
    : r.found
    ? `This file is a copy delivered${recipient ? ` to ${recipient}` : " to a specific recipient"} on ${fmt(r.downloaded_at)}` +
      ` (${r.mode === "proof" ? "proof" : "original"}${fileName ? ` of “${fileName}”` : ""}).` + reshareText(r)
    : verdictText(r);

  return (
    <>
      <Header r={r} title="Trace summary" />
      <section className={`report-verdict big ${r.found ? "hit" : ""}`}>{verdict}</section>

      <h2>Key facts</h2>
      <Rows rows={[
        ...(isVault
          ? [
              ["Matched file", r.file_name],
              ["Source", "Direct vault original (unwatermarked)"],
              ["Changes detected", alterations(r)],
              ...(r.tamper?.performed
                ? [["Integrity & inpainting", r.tamper.tampered ? `Localized tampering detected (${r.tamper.tampered_pct}% altered)` : "Authentic (no inpainting detected)"]]
                : []),
            ] as [string, React.ReactNode][]
          : r.found
          ? [
              ["Recipient", recipient ?? "Identified; withheld in this summary"],
              ...(fileName ? [["Original file", fileName]] : []),
              ["Delivered", `${fmt(r.downloaded_at)} as ${r.mode === "proof" ? "a proof (reduced size, visibly marked)" : "the full original"}`],
              ["Changes made to the copy", alterations(r)],
              ...(r.tamper?.performed
                ? [["Integrity & inpainting", r.tamper.tampered ? `Localized tampering detected (${r.tamper.tampered_pct}% altered)` : "Authentic (no inpainting detected)"]]
                : []),
            ] as [string, React.ReactNode][]
          : [
              ["Result", r.reason],
              ...(r.tamper?.performed
                ? [["Integrity & inpainting", r.tamper.tampered ? `Localized tampering detected (${r.tamper.tampered_pct}% altered)` : "Authentic (no inpainting detected)"]]
                : []),
            ] as [string, React.ReactNode][]),
        ["File examined", `${privacy.report_show_file_name ? `${a.file_name} · ` : ""}${r.file.format} · ${r.file.width} × ${r.file.height} px · ${formatBytes(r.file.bytes)}`],
        ["Analysed image fingerprint (SHA-256)", <code key="h">{a.sha256}</code>],
        ["Rights", rightsSummary(r)],
        ["Checked", privacy.report_show_analyst ? `${a.analysed_by} · ${fmt(a.analysed_at)}` : fmt(a.analysed_at)],
      ]} />

      <p className="report-small">
        {r.found
          ? isVault
            ? "This image was matched against an unwatermarked reference in your vault via geometric feature alignment."
            : "Every copy shared through CyberShield carries an invisible identifier unique to its recipient. The identifier recovered from this file matches the delivery above in the sender's records."
          : "Every copy shared through CyberShield carries an invisible identifier unique to its recipient. None matching this account's deliveries was found in this file."}{" "}
        A full forensic report with technical details is available from the sender on request. The fingerprint above
        identifies the exact file examined.
      </p>
      <Footer r={r} />
    </>
  );
}

/** Everything: all findings and how they were obtained. */
function FullReport({ r }: { r: Trace }) {
  const a = r.analysis;
  const p = r.provenance;
  const reg = r.registration;
  const t = reg.transform;
  const onlyUntrusted = !!p && p.issues.length > 0 && p.issues.every((i) => i === "signingCredential.untrusted");
  const isVault = r.found && (r.visual_only || r.mode === "vault_original");

  return (
    <>
      <Header r={r} title="Forensic trace report" />
      <section className={`report-verdict ${r.found ? "hit" : ""}`}>{verdictText(r)}</section>

      <h2>1. Summary of findings</h2>
      <Rows rows={[
        ["Forensic watermark", r.found && !isVault ? `Match: ${r.recipient_email}` : isVault ? "Unwatermarked copy" : "No match"],
        ["Vault original match", isVault ? `Matched vault file: ${r.file_name} (${reg.inliers ?? 0} inliers)` : "—"],
        ["Integrity & inpainting", r.tamper?.performed ? (r.tamper.tampered ? `Modified (${r.tamper.tampered_pct}% altered surface across ${r.tamper.tampered_tile_count} tiles)` : "Authentic (no inpainting detected)") : "Not performed"],
        ["Geometric alterations", alterations(r)],
        ["Content Credentials (C2PA)", p ? `${p.state}${onlyUntrusted ? " (development certificate)" : ""}` : "Not present"],
        ["EXIF", r.exif.present ? `Present${r.exif.gps ? ", includes GPS location" : ", no GPS"}` : "Not present"],
        ["XMP rights", r.xmp.present ? (r.xmp.ai_opt_out ? "Present, AI training reserved" : "Present, no AI opt-out") : "Not present"],
      ]} />

      <h2>2. File examined</h2>
      <Rows rows={[
        ["File name (as uploaded)", a.file_name],
        ["SHA-256", <code key="h">{a.sha256}</code>],
        ["Format", r.file.format],
        ["Dimensions", `${r.file.width} × ${r.file.height} px`],
        ["Size", `${formatBytes(r.file.bytes)} (${r.file.bytes.toLocaleString()} bytes)`],
      ]} />

      <h2>3. Forensic watermark &amp; matching</h2>
      {r.found ? (
        isVault ? (
          <Rows rows={[
            ["Result", "Matched to vault original via feature alignment (unwatermarked copy)"],
            ["Original file in vault", r.file_name],
            ["Matching points (SIFT)", `${reg.inliers ?? 0} geometric inliers`],
            ["Geometric transformation", alterations(r)],
            ["Watermark detected", "None (image originated directly from unwatermarked vault original)"],
          ]} />
        ) : (
          <Rows rows={[
            ["Result", "Match found in the sender's delivery records"],
            ["Recipient", r.recipient_email],
            ["Original file", r.file_name],
            ["Delivered as", r.mode === "proof" ? "Proof (reduced size, visibly marked)" : "Original"],
            ["Downloaded", fmt(r.downloaded_at)],
            ["Mark ID (64-bit)", <code key="m">{r.mark_id}</code>],
            ["Share ID", <code key="s">{r.share_id}</code>],
            ...(r.redistribution
              ? [
                  ["Re-shared by (custody chain)", r.redistribution.via.join(" → ")],
                  ["Mark read from this file", <code key="l">{r.redistribution.leaked_mark_id}</code>],
                  ["Leaked copy delivered", fmt(r.redistribution.leaked_delivered_at)],
                ] as [string, React.ReactNode][]
              : []),
            ["Read method", a.tier4_deep_recovery ? "Tier 4: Deep Semantic Decoder (Adobe TrustMark, survived AI inpainting)" : reg.matched ? "Non-blind: geometric registration against the original, then decoding" : "Blind: decoded directly (with resize resynchronisation if needed)"],
            ["Watermark layer decoded", a.tier4_deep_recovery ? "Deep Semantic Neural Layer (BCH-4 ECC Valid)" : reg.matched ? reg.layer : "fine or coarse (direct)"],
          ]} />
        )
      ) : (
        <Rows rows={[
          ["Result", "No identifier matching this account's deliveries"],
          ["Detail", r.reason],
          ["Delivered sizes checked (resize)", a.resync_sizes_checked],
          ["Originals compared (registration)", reg.attempted ? reg.candidates_checked ?? 0 : "Not needed"],
        ]} />
      )}

      {reg.attempted && (
        <>
          <h3>Geometric registration</h3>
          <Rows rows={[
            ["Attempted", reg.attempted ? "Yes (direct decoding did not succeed)" : "No"],
            ["Originals screened", reg.candidates_checked ?? 0],
            ["Outcome", reg.error ? "Error during registration" : reg.matched ? "Aligned and decoded" : "No original matched"],
            ...(t
              ? ([
                  ["Matching feature points (RANSAC inliers)", reg.inliers],
                  ["Scale (copy px per original px)", t.leak_scale ?? "—"],
                  ["Rotation", `${t.rotation_deg}°`],
                  ["Mirrored", t.mirrored ? "Yes" : "No"],
                  ["Perspective distortion", t.perspective ? "Yes" : "No"],
                  ["Area of original present", `${Math.round(t.area_covered * 100)}%`],
                ] as [string, React.ReactNode][])
              : []),
          ]} />
        </>
      )}

      <h2>4. Localized integrity &amp; inpainting analysis</h2>
      {r.tamper?.performed ? (
        <>
          <Rows rows={[
            ["Tamper verdict", r.tamper.tampered ? "Localized modifications / inpainting detected" : "Authentic: no localized edits detected"],
            ["Altered surface area", `${r.tamper.tampered_pct}% (${r.tamper.tampered_tile_count} of ${r.tamper.total_tile_count} tiles)`],
            ["Noise floor (MAD)", `${r.tamper.noise_floor}`],
            ["Outlier sensitivity", `${r.tamper.sensitivity}× threshold`],
          ]} />
          {r.tamper.overlay_base64 && (
            <div style={{ marginTop: 12 }}>
              <img src={r.tamper.overlay_base64} alt="Tamper Heatmap" style={{ maxWidth: 440, borderRadius: 6, border: "1px solid #ccc" }} />
            </div>
          )}
        </>
      ) : (
        <p className="muted">Integrity comparison against original reference was not performed.</p>
      )}

      <h2>5. Content Credentials (C2PA)</h2>
      {p ? (
        <>
          <Rows rows={[
            ["Validation state", p.state],
            ["Trust", onlyUntrusted ? "Signature valid; signing certificate not on the public C2PA trust list" : p.issues.length ? p.issues.join(", ") : "No issues"],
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
          {(p.history ?? []).length > 0 && (
            <>
              <h3>Earlier Content Credentials (parent manifests)</h3>
              <ol className="report-list">
                {p.history!.map((h, i) => (
                  <li key={i}>{h.generator ?? "Unknown"}{h.signed_by ? `, signed by ${h.signed_by}` : ""}{h.signed_at ? `, ${fmt(h.signed_at)}` : ""}
                    {h.actions.filter(Boolean).length ? ` — ${h.actions.filter(Boolean).join("; ")}` : ""}</li>
                ))}
              </ol>
            </>
          )}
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
            {p.checks_passed.map((c, i) => <li key={`ok${i}`}>✓ <code>{c}</code></li>)}
            {p.issues.map((c, i) => <li key={`no${i}`}>✗ <code>{c}</code></li>)}
          </ul>
        </>
      ) : (
        <p>No C2PA manifest present. Re-saving, editing or uploading to most platforms removes it; its absence does not
          affect the watermark result.</p>
      )}

      <h2>6. EXIF metadata</h2>
      {r.exif.present ? (
        <Rows rows={[
          ["GPS location", r.exif.gps ? "PRESENT — the file reveals a location" : "None"],
          ["Tag count", r.exif.tag_count],
          ...Object.entries(r.exif.fields) as [string, string][],
          ...(r.exif.other_tags.length ? [["Other tags", r.exif.other_tags.join(", ")] as [string, string]] : []),
        ]} />
      ) : <p>No EXIF metadata present.</p>}

      <h2>7. XMP rights metadata</h2>
      {r.xmp.present ? (
        <Rows rows={[
          ["AI training / TDM", r.xmp.ai_opt_out ? "Reserved (opt-out present)" : "No opt-out found"],
          ...Object.entries(r.xmp.fields) as [string, string][],
        ]} />
      ) : <p>No XMP metadata present.</p>}

      <h2>8. Chain of custody and reproducibility</h2>
      <Rows rows={[
        ["Report ID", <code key="r">{a.report_id}</code>],
        ["Analysis performed", `${fmt(a.analysed_at)} (server time)`],
        ["Performed by (account)", a.analysed_by],
        ["Evidence image SHA-256", <code key="h2">{a.sha256}</code>],
        ["Evidence retained by service", "No. The uploaded file is held in temporary storage only during analysis, then deleted"],
        ["Delivery record source", "The sender's watermark log (mark ID → recipient, share, time, delivered size)"],
      ]} />
      <p className="report-small">
        To confirm this report refers to a given image, compute the <b>image&apos;s</b> SHA-256 (not this PDF&apos;s, which
        changes each time it is printed) and compare it with the value above, e.g.
        Windows PowerShell <code>Get-FileHash -Algorithm SHA256 &lt;file&gt;</code>, macOS/Linux{" "}
        <code>shasum -a 256 &lt;file&gt;</code>. Keep the original evidence file unchanged; any modification changes the fingerprint.
      </p>

      <h2>9. Method and limitations</h2>
      <p className="report-small">
        <b>Forensic watermark.</b> At download time each copy receives a random 64-bit identifier (plus a 16-bit checksum),
        embedded invisibly in the luminance of the image in two layers: a fine layer (8×8-pixel DCT blocks) and a coarse
        layer (≈32×32-pixel patterns), using keyed quantisation-index modulation with many repetitions and majority
        voting. The identifier is recorded with the recipient, share, time and delivered size. Decoding requires a key
        held only by the service.
      </p>
      <p className="report-small">
        <b>Decoding.</b> The file is first decoded directly, and at every size this account delivered (to undo resizing).
        If that fails, it is registered against the account&apos;s own originals (SIFT feature matching with RANSAC, then
        sub-pixel ECC refinement), warped back to its delivered geometry, and decoded using only the regions the file
        contains. A result is reported only if the recovered identifier matches a delivery recorded for this account;
        a random 64-bit value matching a real record by chance is negligibly unlikely.
      </p>
      <p className="report-small">
        <b>Limitations.</b> Very small crops, heavy filters or retouching, collages, and some photographs of screens may
        prevent decoding; a &ldquo;no match&rdquo; result is therefore not proof that a file is unrelated. C2PA
        credentials and EXIF/XMP metadata are reported as found; they are easily removed or altered, so their absence
        is not evidence either way.
      </p>

      <h2>Appendix A. Raw analysis data</h2>
      <pre className="report-raw">{JSON.stringify(r, null, 2)}</pre>
      <Footer r={r} />
    </>
  );
}

/** Print-only trace report (browser "Save as PDF"). */
export default function TraceReport({ r, variant, privacy = DEFAULT_PRIVACY }: {
  r: Trace; variant: ReportVariant; privacy?: ReportPrivacy;
}) {
  return (
    <article className="trace-report print-only" aria-hidden="true">
      {variant === "simple" ? <SimpleReport r={r} privacy={privacy} /> : <FullReport r={r} />}
    </article>
  );
}
