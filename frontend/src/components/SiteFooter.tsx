import Link from "next/link";

export default function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="site-footer-inner">
        <div className="footer-top">
          <div className="footer-brand">
            <b>CyberShield</b>
            <span className="muted">Encrypted storage and traceable delivery for photographers.</span>
          </div>
          <nav className="footer-links" aria-label="Footer">
            <div>
              <span className="eyebrow">Platform</span>
              <Link href="/login">Sign in</Link>
              <Link href="/register">Register</Link>
            </div>
            <div>
              <span className="eyebrow">Legal</span>
              <Link href="/terms">Terms of Service</Link>
            </div>
          </nav>
        </div>

        {/* Big Antigravity-style wordmark */}
        <div className="footer-wordmark-wrapper" aria-hidden="true">
          <svg
            className="footer-wordmark-svg"
            viewBox="0 0 1060 175"
            width="100%"
            preserveAspectRatio="xMinYMid meet"
          >
            <text
              x="0"
              y="142"
              className="footer-wordmark-text"
            >
              CyberShield
            </text>
          </svg>
        </div>

        <div className="footer-bottom muted">
          © {new Date().getFullYear()} CyberShield · Development build v2.0.1
        </div>
      </div>
    </footer>
  );
}
