import Link from "next/link";
import { ArtShield, MarkWhite } from "@/components/Brand";

const VAULT_ROWS = [
  { name: "harbour_dawn_final.tif", key: "key · 3f9a…c21e", color: "var(--color-status-info)" },
  { name: "portrait_session_04.jpg", key: "key · 81bd…07fa", color: "var(--color-status-processing)" },
  { name: "wedding_selects_17.jpg", key: "key · c40e…9d12", color: "var(--color-status-ready)" },
  { name: "brand_shoot_hero.png", key: "key · 5a77…e3b0", color: "var(--color-status-failed)" },
];

const FAN_COPIES = [
  { who: "client@agency.co", meta: "payload · B21E-04DD" },
  { who: "editor@magazine.com", meta: "payload · 7F3A-91C2" },
  { who: "studio@northlight.photo", meta: "payload · 4C08-E6A1" },
];

export default function Home() {
  return (
    <div className="lp">
      {/* 0. Hero */}
      <header className="hero">
        <ArtShield className="hero-shield" />
        <div className="wrap">
          <nav className="lp-nav" aria-label="Landing navigation">
            <Link className="lp-brand" href="/">
              <MarkWhite />
              <span>CyberShield</span>
            </Link>
            <div className="nav-links">
              <span><a href="#story">How it works</a></span>
              <span><a href="#limits">Limits</a></span>
              <span><Link href="/login">Sign in</Link></span>
              <Link className="btn white" href="/register">Get started free</Link>
            </div>
          </nav>

          <div>
            <span className="label eyebrow">Encrypted storage &amp; leak tracing</span>
            <h1>Every copy carries a name.</h1>
            <p className="hero-lead">
              Store your photos encrypted. Share proofs that are invisibly watermarked to each recipient. If one leaks, find out who.
            </p>
            <div className="hero-cta">
              <Link className="btn white" href="/register">Create a free account</Link>
              <a className="text" href="#story">See how a leak gets traced ↓</a>
            </div>
          </div>
        </div>
      </header>

      <main id="story">
        {/* 1. The leak */}
        <section className="chapter problem">
          <div className="wrap">
            <span className="ch-num">01 — The leak</span>
            <h2>You sent twelve proofs. <span>One of them ended up online.</span></h2>
            <div className="sheet" aria-hidden="true">
              {Array.from({ length: 12 }, (_, idx) => (
                <div key={idx} className={`frame${idx === 8 ? " leaked" : ""}`} />
              ))}
            </div>
            <div className="problem-foot">
              <p>
                Every client got the same file. So when it shows up on someone else&apos;s feed, uncredited,{" "}
                <b>there&apos;s no way to know who shared it</b> — and no proof it was yours.
              </p>
              <span className="label">This is the story of that one photo ↓</span>
            </div>
          </div>
        </section>

        {/* 2. Store */}
        <section className="chapter">
          <div className="wrap chapter-grid">
            <div>
              <span className="ch-num">02 — Store</span>
              <h2>It starts in a vault.</h2>
              <p className="body">
                Upload at full quality, straight into encrypted storage. <b>Every file is encrypted on our servers with its own key</b>,
                and unlocking it takes a server secret plus your password or recovery key.
              </p>
              <ul className="points">
                <li><span className="label">Per file</span><span>Its own encryption key</span></li>
                <li><span className="label">Upload</span><span>Streams directly to storage, full resolution</span></li>
                <li><span className="label">Sign-in</span><span>Password plus authenticator code</span></li>
              </ul>
            </div>
            <div className="card vault" aria-hidden="true">
              {VAULT_ROWS.map((row) => (
                <div key={row.name} className="vrow">
                  <div className="thumb" style={{ background: row.color }} />
                  <span className="name">{row.name}</span>
                  <span className="key">{row.key}</span>
                  <span className="lock">● SEALED</span>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* 3. Share */}
        <section className="chapter">
          <div className="wrap chapter-grid flip">
            <div>
              <span className="ch-num">03 — Share</span>
              <h2>Then every copy gets a name.</h2>
              <p className="body">
                When you share, each recipient gets <b>their own proof with an invisible watermark</b> tied to them. It looks identical. It isn&apos;t.
              </p>
              <ul className="points">
                <li><span className="label">Access</span><span>One-time passcode sent by email</span></li>
                <li><span className="label">Limits</span><span>Custom download count and expiry</span></li>
                <li><span className="label">Watermark</span><span>On or off, per file</span></li>
              </ul>
            </div>
            <div className="fan-stage" aria-hidden="true">
              <div className="fan">
                <div className="original">
                  <span className="label">Your original</span>
                  <div className="frame" />
                </div>
                <svg className="fan-lines" viewBox="0 0 64 300" preserveAspectRatio="none">
                  <path
                    d="M0 150 C32 150 32 50 64 50 M0 150 L64 150 M0 150 C32 150 32 250 64 250"
                    fill="none"
                    stroke="var(--color-border)"
                    strokeWidth="1.5"
                  />
                </svg>
                <div className="copies">
                  {FAN_COPIES.map((c) => (
                    <div key={c.who} className="card copy">
                      <div className="frame" />
                      <div>
                        <div className="who">{c.who}</div>
                        <div className="meta">{c.meta}</div>
                      </div>
                      <span className="badge info">PROOF</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 4. Trace */}
        <section className="chapter">
          <div className="wrap chapter-grid">
            <div>
              <span className="ch-num">04 — Trace</span>
              <h2>So when it leaks, it tells you.</h2>
              <p className="body">
                Drop in the copy you found. CyberShield reads the hidden watermark, checks its Content Credentials and compares it with your originals —{" "}
                <b>then names the recipient it was delivered to.</b>
              </p>
              <ul className="points">
                <li><span className="label">Watermark</span><span>Neural + DCT layers, decoded together</span></li>
                <li><span className="label">Credentials</span><span>Signed C2PA provenance</span></li>
                <li><span className="label">Report</span><span>A printable forensic trace report</span></li>
              </ul>
            </div>
            <div className="card trace-demo" aria-hidden="true">
              <div className="drop">
                <div className="frame" />
                <div>
                  <span className="label">Copy found online</span>
                  <div style={{ fontWeight: 500, fontSize: 14 }}>leak_instagram_crop.jpg</div>
                </div>
              </div>
              <div className="callout">
                <div className="label eyebrow">Match found</div>
                <p style={{ fontSize: 15, lineHeight: "23px" }}>
                  This proof of <b>harbour_dawn_final.tif</b> was delivered to <b>client@agency.co</b> on 18 Nov 2026.
                </p>
              </div>
              <div className="who-big">
                <div>
                  <span className="label">Delivered to</span>
                  <strong>client@agency.co</strong>
                </div>
                <span className="btn ghost-danger">Revoke their link</span>
              </div>
              <dl className="facts">
                <dt className="label">Watermark payload</dt>
                <dd className="mono">B21E-04DD</dd>
                <dt className="label">Changes detected</dt>
                <dd>Cropped · re-compressed</dd>
                <dt className="label">Content Credentials</dt>
                <dd className="ok">Valid · signed by CyberShield</dd>
              </dl>
            </div>
          </div>
        </section>

        {/* 5. Honest limits */}
        <section className="chapter limits" id="limits">
          <div className="wrap">
            <span className="ch-num">05 — Honestly</span>
            <h2 style={{ maxWidth: 900 }}>What it survives — and what it might not.</h2>
            <p className="body" style={{ maxWidth: 640 }}>
              A watermark is evidence, not magic. Here&apos;s where tracing works, and where it can fail.
            </p>
            <div className="limits-grid">
              <div className="card limit">
                <span className="badge ready" style={{ alignSelf: "flex-start" }}>USUALLY SURVIVES</span>
                <h3>Everyday re-sharing</h3>
                <p>
                  Recovery attempts cover cropping and JPEG recompression — what happens when an image is screenshotted, resized or re-uploaded to social media.
                </p>
              </div>
              <div className="card limit no">
                <span className="badge failed" style={{ alignSelf: "flex-start" }}>MAY PREVENT TRACING</span>
                <h3>Heavy, deliberate edits</h3>
                <p>
                  Severe edits, including AI diffusion removal and inpainting, may destroy the watermark. When a match is uncertain, CyberShield says so instead of guessing.
                </p>
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* 6. CTA + Footer */}
      <section className="cta" id="start">
        <ArtShield className="hero-shield" />
        <div className="wrap" style={{ position: "relative", zIndex: 1 }}>
          <span className="ch-num" style={{ color: "#ffffff" }}>06 — Your turn</span>
          <h2>Put a name on your next proof.</h2>
          <p>
            Create a vault, upload a photo, share it once. That&apos;s all it takes for every copy to carry a name.
          </p>
          <Link className="btn white" href="/register">Create a free account</Link>
          <footer className="lp-foot">
            <span className="label">CyberShield · Encrypted storage &amp; leak tracing</span>
            <Link className="label" href="/terms">Terms</Link>
          </footer>
        </div>
      </section>
    </div>
  );
}
