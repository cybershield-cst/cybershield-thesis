import Link from "next/link";
import { Mark } from "@/components/Brand";

export default function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="site-footer-inner">
        <div className="footer-top">
          <div className="footer-brand">
            <span className="brand">
              <Mark />
              <span>CyberShield</span>
            </span>
            <span className="small muted">Encrypted storage and traceable file delivery.</span>
          </div>
          <nav className="footer-links" aria-label="Footer">
            <div>
              <span className="label eyebrow">Platform</span>
              <Link href="/login">Sign in</Link>
              <Link href="/register">Register</Link>
            </div>
            <div>
              <span className="label eyebrow">Legal</span>
              <Link href="/terms">Terms of Service</Link>
            </div>
          </nav>
        </div>
        <div className="footer-bottom small muted">
          <span>© {new Date().getFullYear()} CyberShield · Development build v2.0.2</span>
        </div>
      </div>
    </footer>
  );
}
