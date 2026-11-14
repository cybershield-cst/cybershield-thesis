import Link from "next/link";

export const metadata = { title: "Page not found · CyberShield" };

// Replaces Next's default 404 (hard-coded black/white styles) so it follows the site theme.
// nginx serves the exported 404.html with a real 404 status for every unknown path.
export default function NotFound() {
  return (
    <main>
      <span className="eyebrow">Error 404</span>
      <h1>Page not found</h1>
      <p className="lead">
        This page doesn&apos;t exist or has moved. If you followed a share link, check that you copied all of it.
      </p>
      <div className="row">
        <Link href="/" className="button">Go to home</Link>
        <Link href="/login" className="button secondary">Sign in</Link>
      </div>
    </main>
  );
}
