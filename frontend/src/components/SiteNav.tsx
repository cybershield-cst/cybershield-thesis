"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";
import { Mark } from "@/components/Brand";
import { ACCOUNT_UPDATED_EVENT, api, post } from "@/lib/api";

export { Mark };

interface SvgBaseProps {
  children: React.ReactNode;
}

function NavIcon({ children }: SvgBaseProps) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  );
}

const FilesIcon = () => (
  <NavIcon>
    <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
  </NavIcon>
);

const TraceIcon = () => (
  <NavIcon>
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-3.5-3.5" />
  </NavIcon>
);

const ReportsIcon = () => (
  <NavIcon>
    <path d="M7 3h7l5 5v13H7z" />
    <path d="M10 13h6M10 17h6" />
  </NavIcon>
);

const ProfileIcon = () => (
  <NavIcon>
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21a8 8 0 0 1 16 0" />
  </NavIcon>
);

const AccountIcon = () => (
  <NavIcon>
    <rect x="4" y="10" width="16" height="11" rx="2" />
    <path d="M8 10V7a4 4 0 0 1 8 0v3" />
  </NavIcon>
);

const AdminIcon = () => (
  <NavIcon>
    <path d="M12 3 4 6v6c0 4.5 3.4 8 8 9 4.6-1 8-4.5 8-9V6z" />
    <path d="m9 12 2 2 4-4" />
  </NavIcon>
);

const SignOutIcon = () => (
  <NavIcon>
    <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
    <polyline points="16 17 21 12 16 7" />
    <line x1="21" y1="12" x2="9" y2="12" />
  </NavIcon>
);

const LogInIcon = () => (
  <NavIcon>
    <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
    <polyline points="10 17 15 12 10 7" />
    <line x1="15" y1="12" x2="3" y2="12" />
  </NavIcon>
);

const RegisterIcon = () => (
  <NavIcon>
    <path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
    <circle cx="8.5" cy="7" r="4" />
    <line x1="20" y1="8" x2="20" y2="14" />
    <line x1="23" y1="11" x2="17" y2="11" />
  </NavIcon>
);

interface NavLinkItem {
  href: string;
  label: string;
  icon: React.ReactNode;
}

const APP_NAV_ITEMS: NavLinkItem[] = [
  { href: "/dashboard", label: "My files", icon: <FilesIcon /> },
  { href: "/trace", label: "Trace", icon: <TraceIcon /> },
  { href: "/reports", label: "Reports", icon: <ReportsIcon /> },
  { href: "/settings", label: "Profile", icon: <ProfileIcon /> },
  { href: "/account", label: "Account", icon: <AccountIcon /> },
];

const PUBLIC_NAV_ITEMS: NavLinkItem[] = [
  { href: "/login", label: "Sign in", icon: <LogInIcon /> },
  { href: "/register", label: "Register", icon: <RegisterIcon /> },
];

function normalizePath(pathname: string | null): string {
  if (!pathname) return "/";
  const trimmed = pathname.replace(/\/+$/, "");
  return trimmed || "/";
}

/** "page": you are on this exact page. "section": you are on a page inside it
 *  (e.g. /admin/users under /admin). Only "page" earns aria-current="page";
 *  a section match is shown visually but would mislead screen readers. */
function matchState(href: string, pathname: string): "page" | "section" | null {
  const clean = normalizePath(pathname);
  if (clean === href) return "page";
  return clean.startsWith(`${href}/`) ? "section" : null;
}

function activeProps(href: string, pathname: string) {
  const state = matchState(href, pathname);
  return {
    "aria-current": state === "page" ? ("page" as const) : undefined,
    className: state ? "active-link" : undefined,
  };
}

function getInitials(displayName?: string | null, email?: string | null): string {
  const src = (displayName ?? "").trim();
  if (src) {
    const parts = src.split(/\s+/);
    if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
    return src.slice(0, 2).toUpperCase();
  }
  const em = (email ?? "CS").replace(/[^a-zA-Z0-9]/g, "");
  return (em.slice(0, 2) || "CS").toUpperCase();
}

function getWhoLabel(displayName: string | null, email: string): string {
  const trimmed = displayName?.trim();
  if (trimmed) return trimmed;
  return email ? email.split("@")[0] : "Vault";
}

function navItemsFor(signedIn: boolean | null): NavLinkItem[] {
  if (signedIn === null) return [];
  return signedIn ? APP_NAV_ITEMS : PUBLIC_NAV_ITEMS;
}

type SessionInfo = {
  signedIn: boolean | null;
  isAdmin: boolean;
  email: string;
  displayName: string | null;
};

const EMPTY_SESSION: SessionInfo = { signedIn: false, isAdmin: false, email: "", displayName: null };

function useNavSession(pathname: string) {
  const [session, setSession] = useState<SessionInfo>({
    signedIn: null,
    isAdmin: false,
    email: "",
    displayName: null,
  });

  useEffect(() => {
    let cancelled = false;
    api<{ user_id?: string; email?: string; display_name?: string | null; is_admin?: boolean }>("/auth/me")
      .then((data) => {
        if (cancelled) return;
        setSession({
          signedIn: true,
          isAdmin: Boolean(data?.is_admin),
          email: data?.email ?? "",
          displayName: data?.display_name ?? null,
        });
      })
      .catch(() => {
        if (!cancelled) setSession(EMPTY_SESSION);
      });
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  useEffect(() => {
    const onAccountUpdated = (e: Event) => {
      const displayName = (e as CustomEvent<{ display_name: string | null }>).detail?.display_name ?? null;
      setSession((s) => ({ ...s, displayName }));
    };
    window.addEventListener(ACCOUNT_UPDATED_EVENT, onAccountUpdated);
    return () => window.removeEventListener(ACCOUNT_UPDATED_EVENT, onAccountUpdated);
  }, []);

  return { session, clearSession: () => setSession(EMPTY_SESSION) };
}

function AdminNavSection({ cleanPath }: { cleanPath: string }) {
  return (
    <>
      <span className="label nav-label">Admin</span>
      <nav className="nav nav-admin" aria-label="Admin">
        <Link href="/admin" title="Control center" {...activeProps("/admin", cleanPath)}>
          <AdminIcon />
          <span>Control center</span>
        </Link>
      </nav>
    </>
  );
}

function SidebarFooter({
  displayName,
  email,
  onSignOut,
}: {
  displayName: string | null;
  email: string;
  onSignOut: () => void;
}) {
  return (
    <div className="sidebar-foot">
      <span className="avatar" aria-hidden="true">{getInitials(displayName, email)}</span>
      <div className="who">
        {getWhoLabel(displayName, email)}
        {email && <span>{email}</span>}
      </div>
      <button
        type="button"
        className="btn secondary small sidebar-signout"
        onClick={onSignOut}
        aria-label="Sign out"
        title="Sign out"
      >
        <SignOutIcon />
        <span className="signout-label">Sign out</span>
      </button>
    </div>
  );
}

export default function SiteNav() {
  const pathname = usePathname() ?? "/";
  const router = useRouter();
  const { session, clearSession } = useNavSession(pathname);

  async function handleSignOut() {
    await post("/auth/logout").catch(() => {});
    clearSession();
    router.push("/login");
  }

  const navItems = navItemsFor(session.signedIn);
  const cleanPath = normalizePath(pathname);

  return (
    <aside className="sidebar" aria-label="App navigation">
      <div className="sidebar-head">
        <Link href={session.signedIn ? "/dashboard" : "/"} className="brand" title="CyberShield">
          <Mark />
          <span>CyberShield</span>
        </Link>
      </div>

      <nav className="nav" aria-label="Main">
        {navItems.map((item) => (
          <Link key={item.href} href={item.href} title={item.label} {...activeProps(item.href, cleanPath)}>
            {item.icon}
            <span>{item.label}</span>
          </Link>
        ))}
      </nav>

      {session.signedIn === true && session.isAdmin && <AdminNavSection cleanPath={cleanPath} />}

      {session.signedIn === true && (
        <SidebarFooter displayName={session.displayName} email={session.email} onSignOut={handleSignOut} />
      )}
    </aside>
  );
}
