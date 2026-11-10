import Link from "next/link";

const BADGES = [
  "Per-File Encrypted Vault",
  "3-Layer Neural & DCT Watermarking",
  "Direct S3 Streaming & Async Forensics",
  "One-Time Passcode Delivery",
  "C2PA Content Credentials",
];

const STEPS = [
  {
    n: "1",
    title: "Store Securely",
    body: "Upload photos, documents, and other files at full quality directly to an encrypted vault.",
  },
  {
    n: "2",
    title: "Share with Control",
    body: "Send protected files and folders with one-time passcodes, custom download limits, and per-file forensic watermark toggles.",
  },
  {
    n: "3",
    title: "Trace Leaks Instantly",
    body: "Stream suspect images directly to the vault. Our async forensic engine decodes neural and DCT watermarks to uncover the exact recipient.",
  },
];

const LAYERS = [
  {
    n: "01",
    label: "Storage",
    color: "var(--sky)",
    title: "Direct S3 & Split-Secret Vault",
    body: "Presigned direct S3 streaming eliminates gateway memory limits. Assets are sealed with per-file keys, protecting storage at rest against unauthorized access.",
  },
  {
    n: "02",
    label: "Access",
    color: "var(--yellow)",
    title: "Verified Delivery",
    body: "Recipients verify access via short-lived passcodes with custom download quotas and automatic expiry.",
  },
  {
    n: "03",
    label: "Forensics",
    color: "var(--green)",
    title: "3-Layer Defense-in-Depth",
    body: "Combines an optional Adobe TrustMark AI neural watermark with coarse and fine DCT domain blocks. Recovery attempts cover cropping and JPEG recompression; severe edits, including diffusion removal and inpainting, may prevent tracing.",
  },
  {
    n: "04",
    label: "Provenance",
    color: "var(--pink)",
    title: "C2PA & Custody Chain",
    body: "Cryptographically signed credentials assert copyright attribution and track secondary re-shares.",
  },
];

export default function Home() {
  return (
    <main className="landing">
      <section className="hero-section">
        <span className="eyebrow">Encrypted Storage &amp; Leak Tracing</span>
        <h1 className="hero">
          <span className="hero-title-main">The encrypted transfer vault.</span>{" "}
          <span className="hero-title-sub">Store securely. Share safely. Trace leaks.</span>
        </h1>
        <p className="lead">
          Encrypted storage and transfer for anyone who shares files that matter. Send protected files
          and folders, and trace leaked images back to their recipient with invisible forensic watermarks.
        </p>

        <div className="pill-strip">
          {BADGES.map((b) => (
            <span key={b} className="landing-pill">{b}</span>
          ))}
        </div>

        <div className="actions">
          <Link href="/register" className="button">Get started free</Link>
          <Link href="/login" className="button secondary">Sign in</Link>
        </div>
      </section>

      <section className="section">
        <span className="eyebrow">How it works</span>
        <h2 className="section-title">Store, share, and trace leaks</h2>
        <ol className="steps">
          {STEPS.map((s) => (
            <li key={s.n} className="step">
              <span className="step-n">{s.n}</span>
              <div>
                <h3>{s.title}</h3>
                <p>{s.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="section">
        <span className="eyebrow">Multi-layer defense</span>
        <h2 className="section-title">Four layers of vault protection</h2>
        <p className="lead" style={{ marginBottom: 0 }}>
          From per-file encryption to client delivery and leak attribution, every layer operates independently.
        </p>
        <ol className="layers">
          {LAYERS.map((l) => (
            <li key={l.n} className="layer">
              <div className="layer-head">
                <span className="layer-n">{l.n}</span>
                <span className="swatch" style={{ background: l.color }} />
              </div>
              <span className="eyebrow" style={{ margin: 0 }}>{l.label}</span>
              <h3>{l.title}</h3>
              <p>{l.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="band">
        <div>
          <h2>Store your photography with absolute security.</h2>
          <p>Encrypted storage vaults, granular client delivery, and forensic leak deterrence.</p>
        </div>
        <Link href="/register" className="button inverse">Create a free account</Link>
      </section>
    </main>
  );
}
