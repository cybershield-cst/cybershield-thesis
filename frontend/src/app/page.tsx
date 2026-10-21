import Link from "next/link";

const BADGES = [
  "Zero-Knowledge Split Encryption",
  "Dual-Cascade Forensic Watermarking",
  "Per-Image Watermark Control",
  "92.6% Real-World Attack Survival",
  "Deep Semantic AI-Inpaint Resistance",
  "Optical Tamper Localization & 3D Parallax",
  "C2PA Cryptographic Provenance",
  "One-Time Passcode Client Delivery",
];

const BENCHMARKS = [
  {
    metric: "92.6%",
    label: "Attack Survival Rate",
    desc: "25/27 adversarial conditions survived in empirical stress tests, including commercial AI erasers, compound downscaling, and aggressive cropping.",
  },
  {
    metric: "< 100ms",
    label: "Tier-1 Lattice Recovery",
    desc: "Keyed frequency 2D-DCT QIM extracts recipient identity instantaneously on standard CPU hardware without neural overhead.",
  },
  {
    metric: "16×16 px",
    label: "Tamper Resolution",
    desc: "Pinpoints localized generative inpainting, object erasures, and synthetic retouches with 3D optical parallax false-positive suppression.",
  },
  {
    metric: "100%",
    label: "Zero-Knowledge Secrecy",
    desc: "Split-secret envelope encryption protects every asset at rest; servers and database administrators hold zero decipherable master files.",
  },
];

const STEPS = [
  {
    n: "1",
    title: "Store Securely in the Vault",
    body: "Upload full-resolution RAW, JPEG, TIFF masters and client deliverables (including PDFs and documents) to a zero-knowledge encrypted vault. Split-secret envelope encryption combines server keys with client session credentials—meaning even a complete cloud breach exposes zero decipherable files.",
  },
  {
    n: "2",
    title: "Share with Granular Control",
    body: "Deliver protected client galleries with verified one-time passcodes (OTP), custom download limits, and automated expiry windows. Toggle forensic watermarking on or off per image, ensuring full creative control while clean originals and standard documents flow seamlessly.",
  },
  {
    n: "3",
    title: "Trace Leaks & Audit Tampering",
    body: "If an unauthorized copy surfaces, our live 4-tier forensic scanner recovers the recipient Mark ID with 92.6% compound attack resilience. The optical audit engine flags synthetic edits down to 16×16 tiles while filtering 3D optical parallax shifts, exporting court-admissible audit reports.",
  },
];

const LAYERS = [
  {
    n: "01",
    label: "Storage",
    color: "var(--sky)",
    title: "Zero-Knowledge Storage Vault",
    body: "Split-secret envelope encryption (AES-256-GCM / ChaCha20-Poly1305) ensures master archives remain mathematically indecipherable to hosting providers, database administrators, or unauthorized personnel. Deleting an asset irrevocably shreds its keys.",
  },
  {
    n: "02",
    label: "Access & Delivery",
    color: "var(--yellow)",
    title: "Verified Delivery & Per-File Toggle",
    body: "Clients verify access through short-lived one-time passcodes with download quotas and expiry dates. Creators retain per-image toggle control over forensic watermarking, seamlessly supporting watermarked photos, clean originals, and documents (e.g. PDFs).",
  },
  {
    n: "03",
    label: "Forensics",
    color: "var(--green)",
    title: "4-Tier Dual-Cascade Watermarking",
    body: "Combines keyed frequency-domain 2D-DCT QIM for instant CPU decoding with Adobe TrustMark deep semantic neural embeddings. Proven 92.6% survivable against commercial AI watermark removers, diffusion inpainting, social media recompression, and screenshot crops.",
  },
  {
    n: "04",
    label: "Provenance & Tamper",
    color: "var(--pink)",
    title: "Optical Tamper Localization & C2PA",
    body: "SIFT and sub-pixel ECC registration align suspect images against masters to isolate generative inpainting, erasures, and retouches on a 16×16 tile grid, filtered by 3D parallax safeguards and certified with C2PA provenance credentials.",
  },
];

const VAULT_SECURITY = [
  {
    title: "Split-Secret Envelope Encryption",
    body: "Each file is encrypted with a unique symmetric key derived from server credentials and user authentication secrets. Compromising cloud storage volumes reveals zero decipherable assets.",
  },
  {
    title: "Per-Image Watermark Toggle",
    body: "Granular editorial control over forensic watermarking. Toggle watermarking on or off per file—unwatermarked images and non-image files (such as PDFs) are securely delivered as pristine originals.",
  },
  {
    title: "92.6% Real-World Attack Survival",
    body: "Dual-cascade forensic watermarking stress-tested against real-world commercial AI erasers (LightPDF, Phototune.ai), multi-pass diffusion inpainters, heavy recompression, and compound downscaling.",
  },
  {
    title: "Live 4-Tier Forensic Recovery Pipeline",
    body: "Forensic scanner cascades through direct blind frequency lattice decoding, multi-scale delivery resynchronization, SIFT homography master alignment, and deep semantic neural decoding.",
  },
  {
    title: "Optical Tamper & Inpainting Localization",
    body: "Computer vision alignment pinpoints synthetic modifications, object erasures, and generative fill down to a 16×16 pixel grid, equipped with 3D parallax false-positive suppression.",
  },
  {
    title: "C2PA Provenance & Court-Ready Reports",
    body: "Embedded cryptographically signed C2PA manifests assert copyright attribution and asset lifecycle, paired with court-admissible forensic audit reports linking leaks to recipient emails and timestamps.",
  },
];

export default function Home() {
  return (
    <main className="landing">
      <section>
        <span className="eyebrow">Zero-Knowledge Cloud Storage & Forensics for Photographers</span>
        <h1 className="hero">The zero-knowledge photo vault. Store securely, share safely, trace leaks.</h1>
        <p className="lead">
          Store high-resolution master shoots with split-secret envelope encryption so even a complete server breach reveals zero usable files.
          Deliver protected client galleries with per-image watermark control, and rely on 4-tier dual-cascade forensic watermarks and optical tamper detection to stop and trace unauthorized leaks.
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
        <span className="eyebrow">Empirical Verification</span>
        <h2 className="section-title">Tested against real-world adversarial attacks</h2>
        <p className="lead" style={{ marginBottom: 0 }}>
          Designed to survive deliberate removal attempts, automated generative inpainting, and platform re-encoding.
        </p>
        <div className="stat-strip">
          {BENCHMARKS.map((b) => (
            <div key={b.label} className="stat-card">
              <span className="stat-metric">{b.metric}</span>
              <span className="stat-label">{b.label}</span>
              <p className="stat-desc">{b.desc}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="section">
        <span className="eyebrow">How it works</span>
        <h2 className="section-title">Store, share, trace & audit</h2>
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
          From zero-knowledge encryption in the vault to client delivery and leak attribution, every layer operates independently.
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
        <p className="muted small-print" style={{ marginTop: 16 }}>
          End-to-end cryptographic confidentiality, tamper detection, and verifiable chain of custody.
        </p>
      </section>

      <section className="section">
        <span className="eyebrow">Vault Architecture & Security</span>
        <h2 className="section-title">Built so a breach can never access your work</h2>
        <div className="grid tight">
          {VAULT_SECURITY.map((s) => (
            <div className="feature" key={s.title}>
              <h3>{s.title}</h3>
              <p>{s.body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="band">
        <div>
          <h2>Store your photography with absolute security.</h2>
          <p>Zero-knowledge storage vaults, granular client delivery galleries, and AI-resilient forensic leak deterrence.</p>
        </div>
        <Link href="/register" className="button inverse">Create a free account</Link>
      </section>
    </main>
  );
}
