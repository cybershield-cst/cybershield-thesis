"use client";

import { usePathname } from "next/navigation";
import React from "react";
import SiteNav from "@/components/SiteNav";

const APP_PREFIXES = ["/dashboard", "/trace", "/reports", "/settings", "/account", "/admin"];

function normalizePath(pathname: string | null): string {
  if (!pathname) return "/";
  const trimmed = pathname.replace(/\/+$/, "");
  return trimmed || "/";
}

export function isAppRoute(pathname: string | null): boolean {
  const path = normalizePath(pathname);
  return APP_PREFIXES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  if (isAppRoute(pathname)) {
    return (
      <div className="app">
        <SiteNav />
        {children}
      </div>
    );
  }
  return <>{children}</>;
}
