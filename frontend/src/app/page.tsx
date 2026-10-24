import Link from "next/link";

const BADGES = [
  "Zero-Knowledge Vault",
  "Invisible Forensic Watermarking",
  "One-Time Passcode Delivery",
  "C2PA Content Credentials",
];

const STEPS = [
  {
    n: "1",
    title: "Store Securely",
    body: "Upload full-resolution RAW, JPEG, or TIFF masters to an encrypted vault where only you hold the keys.",
  },
  {
    n: "2",
    title: "Share with Control",
    body: "Send protected client galleries with one-time passcodes, custom download limits, and per-image watermark toggles.",
  },
  {
    n: "3",
    title: "Trace Leaks",
    body: "If an unauthorized copy surfaces online, our forensic scanner recovers the recipient ID to identify the source.",
  },
];

const LAYERS = [
  {
    n: "01",
    label: "Storage",
    color: "var(--sky)",
    title: "Split-Secret Encryption",
    body: "Assets are encrypted with unique keys at rest so even a cloud storage breach reveals zero decipherable files.",
  },
  {
    n: "02",
    label: "Access",
    color: "var(--yellow)",
    title: "Verified Delivery",
    body: "Clients verify access via short-lived passcodes with custom download quotas and automatic expiry.",
  },
  {
    n: "03",
    label: "Forensics",
    color: "var(--green)",
    title: "Dual-Cascade Watermarks",
    body: "Invisible recipient marks survive compression, cropping, and automated watermark removal tools.",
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
        <span className="eyebrow">Zero-Knowledge Storage &amp; Leak Tracing</span>
        <h1 className="hero">
          <span className="hero-title-main">The zero-knowledge photo vault.</span>{" "}
          <span className="hero-title-sub">Store securely. Share safely. Trace leaks.</span>
        </h1>
        <p className="lead">
          Encrypted vault storage for professional photographers. Deliver protected client galleries
          and trace unauthorized leaks with invisible forensic watermarks.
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
          From zero-knowledge encryption to client delivery and leak attribution, every layer operates independently.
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
          <p>Zero-knowledge storage vaults, granular client delivery, and forensic leak deterrence.</p>
        </div>
        <Link href="/register" className="button inverse">Create a free account</Link>
      </section>
    </main>
  );
}
