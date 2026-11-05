"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";
import ThemeToggle from "@/components/ThemeToggle";
import { api, post } from "@/lib/api";

export function Mark({ className = "mark" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill="var(--blue)" />
      <path d="M12 5.5 17.5 7.5v4.3c0 3.4-2.3 5.9-5.5 6.9-3.2-1-5.5-3.5-5.5-6.9V7.5z" fill="var(--on-blue)" />
    </svg>
  );
}

interface SvgBaseProps {
  children: React.ReactNode;
  size?: number;
  strokeWidth?: number;
  className?: string;
}

function SvgBase({
  children,
  size = 17,
  strokeWidth = 2,
  className = "nav-svg-icon",
}: SvgBaseProps) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

const CollapseIcon = () => (
  <SvgBase size={15} strokeWidth={2.2}>
    <polyline points="15 18 9 12 15 6" />
  </SvgBase>
);

const ExpandIcon = () => (
  <SvgBase size={15} strokeWidth={2.2}>
    <polyline points="9 18 15 12 9 6" />
  </SvgBase>
);

function MenuToggleIcon({ open }: { open: boolean }) {
  return (
    <SvgBase size={16} strokeWidth={2.2}>
      {open ? (
        <>
          <line x1="18" y1="6" x2="6" y2="18" />
          <line x1="6" y1="6" x2="18" y2="18" />
        </>
      ) : (
        <>
          <line x1="3" y1="6" x2="21" y2="6" />
          <line x1="3" y1="12" x2="21" y2="12" />
          <line x1="3" y1="18" x2="21" y2="18" />
        </>
      )}
    </SvgBase>
  );
}

const FolderIcon = () => (
  <SvgBase>
    <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
  </SvgBase>
);

const TraceIcon = () => (
  <SvgBase>
    <circle cx="12" cy="12" r="10" />
    <line x1="22" y1="12" x2="18" y2="12" />
    <line x1="6" y1="12" x2="2" y2="12" />
    <line x1="12" y1="6" x2="12" y2="2" />
    <line x1="12" y1="22" x2="12" y2="18" />
  </SvgBase>
);

const ReportsIcon = () => (
  <SvgBase>
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
    <polyline points="14 2 14 8 20 8" />
    <line x1="16" y1="13" x2="8" y2="13" />
    <line x1="16" y1="17" x2="8" y2="17" />
  </SvgBase>
);

const ProfileIcon = () => (
  <SvgBase>
    <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
    <circle cx="12" cy="7" r="4" />
  </SvgBase>
);

const AdminIcon = () => (
  <SvgBase>
    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
  </SvgBase>
);

const AccountIcon = () => (
  <SvgBase>
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
  </SvgBase>
);

const SignOutIcon = () => (
  <SvgBase>
    <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
    <polyline points="16 17 21 12 16 7" />
    <line x1="21" y1="12" x2="9" y2="12" />
  </SvgBase>
);

const LogInIcon = () => (
  <SvgBase>
    <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
    <polyline points="10 17 15 12 10 7" />
    <line x1="15" y1="12" x2="3" y2="12" />
  </SvgBase>
);

const RegisterIcon = () => (
  <SvgBase>
    <path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
    <circle cx="8.5" cy="7" r="4" />
    <line x1="20" y1="8" x2="20" y2="14" />
    <line x1="23" y1="11" x2="17" y2="11" />
  </SvgBase>
);

interface NavLinkItem {
  href: string;
  label: string;
  icon: React.ReactNode;
}

const APP_NAV_ITEMS: NavLinkItem[] = [
  { href: "/dashboard", label: "My files", icon: <FolderIcon /> },
  { href: "/trace", label: "Trace", icon: <TraceIcon /> },
  { href: "/reports", label: "Reports", icon: <ReportsIcon /> },
  { href: "/settings", label: "Profile", icon: <ProfileIcon /> },
  { href: "/account", label: "Account", icon: <AccountIcon /> },
];

const ADMIN_ITEM: NavLinkItem = {
  href: "/admin",
  label: "Admin",
  icon: <AdminIcon />,
};

const PUBLIC_NAV_ITEMS: NavLinkItem[] = [
  { href: "/login", label: "Sign in", icon: <LogInIcon /> },
  { href: "/register", label: "Register", icon: <RegisterIcon /> },
];

function getNavList(signedIn: boolean | null, isAdmin: boolean): NavLinkItem[] {
  if (signedIn === null) return [];
  if (!signedIn) return PUBLIC_NAV_ITEMS;
  return isAdmin ? [...APP_NAV_ITEMS, ADMIN_ITEM] : APP_NAV_ITEMS;
}

function isItemActive(href: string, pathname: string): boolean {
  return href === "/admin" ? pathname.startsWith("/admin") : pathname === href;
}

function useAuthSession(pathname: string) {
  const [signedIn, setSignedIn] = useState<boolean | null>(null);
  const [isAdmin, setIsAdmin] = useState<boolean>(false);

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
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  return { signedIn, setSignedIn, isAdmin, setIsAdmin };
}

interface SidebarLinkProps {
  item: NavLinkItem;
  active: boolean;
  collapsed: boolean;
  pathname: string;
}

function SidebarLink({ item, active, collapsed, pathname }: SidebarLinkProps) {
  const className = `sidebar-nav-link ${active ? "active-link" : ""}`;
  return (
    <Link
      href={item.href}
      className={className}
      title={collapsed ? item.label : undefined}
      aria-current={pathname === item.href ? "page" : undefined}
    >
      {item.icon}
      {!collapsed && <span>{item.label}</span>}
    </Link>
  );
}

interface SidebarFooterProps {
  signedIn: boolean | null;
  collapsed: boolean;
  onSignOut: () => void;
}

function SidebarFooter({ signedIn, collapsed, onSignOut }: SidebarFooterProps) {
  return (
    <div className="sidebar-footer">
      <div className="sidebar-footer-tools">
        <ThemeToggle />
        {signedIn === true && (
          <button
            type="button"
            className="sidebar-signout-btn"
            onClick={onSignOut}
            title={collapsed ? "Sign out" : undefined}
            aria-label="Sign out"
          >
            <SignOutIcon />
            {!collapsed && <span>Sign out</span>}
          </button>
        )}
      </div>
    </div>
  );
}

interface SidebarProps {
  signedIn: boolean | null;
  isAdmin: boolean;
  pathname: string;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onSignOut: () => void;
}

function DesktopSidebar({
  signedIn,
  isAdmin,
  pathname,
  collapsed,
  onToggleCollapse,
  onSignOut,
}: SidebarProps) {
  const navList = getNavList(signedIn, isAdmin);
  const toggleTitle = collapsed ? "Expand navigation" : "Collapse navigation";

  return (
    <aside
      className={`desktop-sidebar ${collapsed ? "collapsed" : ""}`}
      aria-label="Desktop navigation"
    >
      <div className="sidebar-header">
        <Link href="/" className="sidebar-brand" title="CyberShield">
          <Mark />
          {!collapsed && <span className="sidebar-brand-name">CyberShield</span>}
        </Link>
        <button
          type="button"
          className="sidebar-toggle-btn"
          onClick={onToggleCollapse}
          aria-label={toggleTitle}
          title={toggleTitle}
        >
          {collapsed ? <ExpandIcon /> : <CollapseIcon />}
        </button>
      </div>

      <nav className="sidebar-nav mono-links" aria-label="Main navigation">
        {navList.map((item) => (
          <SidebarLink
            key={item.href}
            item={item}
            active={isItemActive(item.href, pathname)}
            collapsed={collapsed}
            pathname={pathname}
          />
        ))}
      </nav>

      <SidebarFooter
        signedIn={signedIn}
        collapsed={collapsed}
        onSignOut={onSignOut}
      />
    </aside>
  );
}

interface MobileNavProps {
  signedIn: boolean | null;
  isAdmin: boolean;
  pathname: string;
  open: boolean;
  onToggleOpen: () => void;
  onClose: () => void;
  onSignOut: () => void;
}

function MobileNavDrawer({
  signedIn,
  isAdmin,
  pathname,
  open,
  onToggleOpen,
  onClose,
  onSignOut,
}: MobileNavProps) {
  const navList = getNavList(signedIn, isAdmin);

  return (
    <header className="site mobile-header">
      <Link href="/" className="brand" onClick={onClose}>
        <Mark />
        <span>CyberShield</span>
      </Link>
      <div className="header-right">
        <ThemeToggle />
        <button
          type="button"
          className={`mobile-menu-btn ${open ? "open" : ""}`}
          onClick={onToggleOpen}
          aria-label={open ? "Close navigation menu" : "Open navigation menu"}
          aria-expanded={open}
        >
          <MenuToggleIcon open={open} />
        </button>
      </div>

      {open && (
        <>
          <div
            className="mobile-nav-backdrop"
            onClick={onClose}
            aria-hidden="true"
          />
          <div
            className="mobile-nav-panel"
            role="dialog"
            aria-modal="true"
            aria-label="Mobile Navigation"
          >
            <div className="mobile-nav-header">
              <span className="eyebrow" style={{ margin: 0 }}>Menu</span>
              <span className="mobile-nav-badge">
                {signedIn === null ? "Loading" : signedIn ? "Signed in" : "Guest"}
              </span>
            </div>
            <nav className="mobile-nav-list">
              {navList.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`mobile-nav-item ${isItemActive(item.href, pathname) ? "active" : ""}`}
                  aria-current={pathname === item.href ? "page" : undefined}
                  onClick={onClose}
                >
                  {item.icon}
                  <span>{item.label}</span>
                </Link>
              ))}
              {signedIn === true && (
                <>
                  <div className="mobile-nav-divider" />
                  <button type="button" className="mobile-nav-signout" onClick={onSignOut}>
                    <SignOutIcon />
                    <span>Sign out</span>
                  </button>
                </>
              )}
            </nav>
          </div>
        </>
      )}
    </header>
  );
}

export default function SiteNav() {
  const pathname = usePathname();
  const router = useRouter();
  const { signedIn, setSignedIn, isAdmin, setIsAdmin } = useAuthSession(pathname);
  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    try {
      const stored = localStorage.getItem("cst-nav-collapsed");
      if (stored === "true") {
        setCollapsed(true);
      }
    } catch {
      // storage unavailable
    }
  }, []);

  function toggleCollapse() {
    const next = !collapsed;
    setCollapsed(next);
    document.documentElement.setAttribute("data-nav-collapsed", String(next));
    try {
      localStorage.setItem("cst-nav-collapsed", String(next));
    } catch {
      // storage unavailable
    }
  }

  // Close mobile drawer on route change
  useEffect(() => {
    setOpen(false);
  }, [pathname]);

  // Close mobile drawer on Escape key
  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open]);

  async function handleSignOut() {
    setOpen(false);
    await post("/auth/logout").catch(() => {});
    setSignedIn(false);
    setIsAdmin(false);
    router.push("/login");
  }

  return (
    <>
      <DesktopSidebar
        signedIn={signedIn}
        isAdmin={isAdmin}
        pathname={pathname}
        collapsed={collapsed}
        onToggleCollapse={toggleCollapse}
        onSignOut={handleSignOut}
      />
      <MobileNavDrawer
        signedIn={signedIn}
        isAdmin={isAdmin}
        pathname={pathname}
        open={open}
        onToggleOpen={() => setOpen(!open)}
        onClose={() => setOpen(false)}
        onSignOut={handleSignOut}
      />
    </>
  );
}
