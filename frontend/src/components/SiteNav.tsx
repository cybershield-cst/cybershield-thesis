"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, post } from "@/lib/api";

function MenuToggleIcon({ open }: { open: boolean }) {
  if (open) {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <line x1="18" y1="6" x2="6" y2="18" />
        <line x1="6" y1="6" x2="18" y2="18" />
      </svg>
    );
  }
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <line x1="3" y1="6" x2="21" y2="6" />
      <line x1="3" y1="12" x2="21" y2="12" />
      <line x1="3" y1="18" x2="21" y2="18" />
    </svg>
  );
}

function FolderIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
    </svg>
  );
}

function TraceIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="10" />
      <line x1="22" y1="12" x2="18" y2="12" />
      <line x1="6" y1="12" x2="2" y2="12" />
      <line x1="12" y1="6" x2="12" y2="2" />
      <line x1="12" y1="22" x2="12" y2="18" />
    </svg>
  );
}

function ReportsIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14 2 14 8 20 8" />
      <line x1="16" y1="13" x2="8" y2="13" />
      <line x1="16" y1="17" x2="8" y2="17" />
    </svg>
  );
}

function ProfileIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
      <circle cx="12" cy="7" r="4" />
    </svg>
  );
}

function AdminIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
    </svg>
  );
}

function AccountIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </svg>
  );
}

function SignOutIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
      <polyline points="16 17 21 12 16 7" />
      <line x1="21" y1="12" x2="9" y2="12" />
    </svg>
  );
}

function LogInIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
      <polyline points="10 17 15 12 10 7" />
      <line x1="15" y1="12" x2="3" y2="12" />
    </svg>
  );
}

function RegisterIcon() {
  return (
    <svg className="mobile-nav-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
      <circle cx="8.5" cy="7" r="4" />
      <line x1="20" y1="8" x2="20" y2="14" />
      <line x1="23" y1="11" x2="17" y2="11" />
    </svg>
  );
}

/** Header links with responsive mobile drawer. Re-checks the session on every navigation,
 *  since sign-in/out and server restarts happen outside this component. */
export default function SiteNav() {
  const pathname = usePathname();
  const router = useRouter();
  const [signedIn, setSignedIn] = useState<boolean | null>(null);
  const [isAdmin, setIsAdmin] = useState<boolean>(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api<{ id: string; email: string; is_admin?: boolean }>("/auth/me")
      .then((data) => {
        if (!cancelled) {
          setSignedIn(true);
          setIsAdmin(Boolean(data?.is_admin));
        }
      })
      .catch(() => {
        if (!cancelled) {
          setSignedIn(false);
          setIsAdmin(false);
        }
      });
    return () => { cancelled = true; };
  }, [pathname]);

  // Close drawer on path change
  useEffect(() => {
    setOpen(false);
  }, [pathname]);

  // Close drawer on Escape key
  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open]);

  async function signOut() {
    setOpen(false);
    await post("/auth/logout").catch(() => {});
    setSignedIn(false);
    setIsAdmin(false);
    router.push("/login");
  }

  // Until the check finishes, render placeholder container
  if (signedIn === null) {
    return <nav className="mono-links desktop-nav" aria-label="Main navigation" />;
  }

  return (
    <div className="nav-container">
      {/* Desktop navigation */}
      <nav className="mono-links desktop-nav" aria-label="Main navigation">
        {signedIn ? (
          <>
            <Link href="/dashboard" className={pathname === "/dashboard" ? "active-link" : ""}>My files</Link>
            <Link href="/trace" className={pathname === "/trace" ? "active-link" : ""}>Trace</Link>
            <Link href="/reports" className={pathname === "/reports" ? "active-link" : ""}>Reports</Link>
            <Link href="/settings" className={pathname === "/settings" ? "active-link" : ""}>Profile</Link>
            <Link href="/account" className={pathname === "/account" ? "active-link" : ""}>Account</Link>
            {isAdmin && (
              <Link href="/admin" className={pathname.startsWith("/admin") ? "active-link" : ""}>
                Admin
              </Link>
            )}
            <button className="nav-link" onClick={signOut}>Sign out</button>
          </>
        ) : (
          <>
            <Link href="/login" className={pathname === "/login" ? "active-link" : ""}>Sign in</Link>
            <Link href="/register" className={pathname === "/register" ? "active-link" : ""}>Register</Link>
          </>
        )}
      </nav>

      {/* Mobile hamburger toggle */}
      <button
        type="button"
        className={`mobile-menu-btn ${open ? "open" : ""}`}
        onClick={() => setOpen(!open)}
        aria-label={open ? "Close navigation menu" : "Open navigation menu"}
        aria-expanded={open}
      >
        <MenuToggleIcon open={open} />
      </button>

      {/* Mobile navigation drawer & backdrop */}
      {open && (
        <>
          <div
            className="mobile-nav-backdrop"
            onClick={() => setOpen(false)}
            aria-hidden="true"
          />
          <div className="mobile-nav-panel" role="dialog" aria-modal="true" aria-label="Mobile Navigation">
            <div className="mobile-nav-header">
              <span className="eyebrow" style={{ margin: 0 }}>Menu</span>
              <span className="mobile-nav-badge">{signedIn ? "Signed in" : "Guest"}</span>
            </div>
            <nav className="mobile-nav-list">
              {signedIn ? (
                <>
                  <Link
                    href="/dashboard"
                    className={`mobile-nav-item ${pathname === "/dashboard" ? "active" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <FolderIcon />
                    <span>My files</span>
                  </Link>
                  <Link
                    href="/trace"
                    className={`mobile-nav-item ${pathname === "/trace" ? "active" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <TraceIcon />
                    <span>Trace</span>
                  </Link>
                  <Link
                    href="/reports"
                    className={`mobile-nav-item ${pathname === "/reports" ? "active" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <ReportsIcon />
                    <span>Reports</span>
                  </Link>
                  <Link
                    href="/settings"
                    className={`mobile-nav-item ${pathname === "/settings" ? "active" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <ProfileIcon />
                    <span>Profile</span>
                  </Link>
                  <Link
                    href="/account"
                    className={`mobile-nav-item ${pathname === "/account" ? "active" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <AccountIcon />
                    <span>Account</span>
                  </Link>
                  {isAdmin && (
                    <Link
                      href="/admin"
                      className={`mobile-nav-item ${pathname.startsWith("/admin") ? "active" : ""}`}
                      onClick={() => setOpen(false)}
                    >
                      <AdminIcon />
                      <span>Admin</span>
                    </Link>
                  )}
                  <div className="mobile-nav-divider" />
                  <button type="button" className="mobile-nav-signout" onClick={signOut}>
                    <SignOutIcon />
                    <span>Sign out</span>
                  </button>
                </>
              ) : (
                <>
                  <Link
                    href="/login"
                    className={`mobile-nav-item ${pathname === "/login" ? "active" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <LogInIcon />
                    <span>Sign in</span>
                  </Link>
                  <Link
                    href="/register"
                    className={`mobile-nav-item ${pathname === "/register" ? "active" : ""}`}
                    onClick={() => setOpen(false)}
                  >
                    <RegisterIcon />
                    <span>Register</span>
                  </Link>
                </>
              )}
            </nav>
          </div>
        </>
      )}
    </div>
  );
}
