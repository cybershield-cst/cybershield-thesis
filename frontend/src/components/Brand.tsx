import Link from "next/link";
import React from "react";

export function Mark({ className = "mark" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill="#0000ff" />
      <path d="M12 5.5 17.5 7.5v4.3c0 3.4-2.3 5.9-5.5 6.9-3.2-1-5.5-3.5-5.5-6.9V7.5z" fill="#fff" />
    </svg>
  );
}

export function MarkWhite({ className = "mark" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill="#fff" />
      <path d="M12 5.5 17.5 7.5v4.3c0 3.4-2.3 5.9-5.5 6.9-3.2-1-5.5-3.5-5.5-6.9V7.5z" fill="#0000ff" />
    </svg>
  );
}

export function ArtShield({ className = "art-shield" }: { className?: string }) {
  return (
    <svg className={className} viewBox="6.5 5.5 11 13.2" aria-hidden="true">
      <path
        d="M12 5.5 17.5 7.5v4.3c0 3.4-2.3 5.9-5.5 6.9-3.2-1-5.5-3.5-5.5-6.9V7.5z"
        fill="none"
        stroke="rgba(255,255,255,.45)"
        strokeWidth=".045"
      />
      <path
        d="M12 7.1 16.1 8.6v3.2c0 2.55-1.72 4.42-4.1 5.17-2.38-.75-4.1-2.62-4.1-5.17V8.6z"
        fill="none"
        stroke="rgba(255,255,255,.28)"
        strokeWidth=".035"
      />
      <path
        d="M12 8.7 14.7 9.7v2.1c0 1.7-1.15 2.95-2.7 3.45-1.55-.5-2.7-1.75-2.7-3.45V9.7z"
        fill="none"
        stroke="rgba(255,255,255,.16)"
        strokeWidth=".025"
      />
    </svg>
  );
}

export function AuthShell({
  artLabel,
  artTitle,
  artText,
  artPoints,
  children,
}: {
  artLabel: string;
  artTitle: string;
  artText: string;
  artPoints: string[];
  children: React.ReactNode;
}) {
  return (
    <div className="auth">
      <section className="auth-art">
        <ArtShield />
        <Link className="brand" href="/">
          <MarkWhite />
          <span>CyberShield</span>
        </Link>
        <div className="quote">
          <span className="label eyebrow">{artLabel}</span>
          <h2>{artTitle}</h2>
          <p>{artText}</p>
        </div>
        <ul>
          {artPoints.map((pt) => (
            <li key={pt}>{pt}</li>
          ))}
        </ul>
      </section>
      <main className="auth-form">
        <div className="inner">{children}</div>
      </main>
    </div>
  );
}

export function SoloShell({
  right,
  wide = false,
  docLayout = false,
  children,
}: {
  right?: React.ReactNode;
  wide?: boolean;
  docLayout?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="solo">
      <header className="solo-top">
        <Link className="brand" href="/">
          <Mark />
          <span>CyberShield</span>
        </Link>
        {right ?? (
          <Link className="btn secondary small" href="/login">
            Sign in
          </Link>
        )}
      </header>
      {docLayout ? (
        <main className="main doc-main">{children}</main>
      ) : (
        <main className="solo-body">
          <div className={`inner${wide ? " wide" : ""}`}>{children}</div>
        </main>
      )}
    </div>
  );
}

export function PageHead({
  eyebrow,
  title,
  lead,
  actions,
}: {
  eyebrow: string;
  title: React.ReactNode;
  lead?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <header className="page-head">
      <div className="titles">
        <span className="label eyebrow">{eyebrow}</span>
        <h1 className="h1">{title}</h1>
        {lead && <p className="lead">{lead}</p>}
      </div>
      {actions && <div className="row">{actions}</div>}
    </header>
  );
}
