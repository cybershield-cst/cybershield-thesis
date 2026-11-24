import Link from "next/link";
import { SoloShell } from "@/components/Brand";

export const metadata = { title: "Page not found · CyberShield" };

// Replaces Next's default 404 (hard-coded black/white styles) so it follows the site theme.
// nginx serves the exported 404.html with a real 404 status for every unknown path.
export default function NotFound() {
  return (
    <SoloShell>
      <span className="label eyebrow">Error 404</span>
      <h1 className="display">No trace.</h1>
      <p className="lead">
        This page doesn&apos;t exist or has moved. If you followed a share link, check that you copied all of it.
      </p>
      <div className="row">
        <Link href="/" className="btn">Go home</Link>
        <Link href="/dashboard" className="btn secondary">My files</Link>
      </div>
    </SoloShell>
  );
}
