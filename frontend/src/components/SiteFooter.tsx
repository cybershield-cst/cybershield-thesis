import Link from "next/link";

export default function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="site-footer-inner">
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
        </nav>
      </div>
      <div className="site-footer-inner footer-bottom muted">
        © {new Date().getFullYear()} CyberShield · Thesis prototype
      </div>
    </footer>
  );
}
