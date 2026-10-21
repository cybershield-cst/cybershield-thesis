"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, post } from "@/lib/api";

/** Header links. Re-checks the session on every navigation, since sign-in/out
 *  and server restarts (which end sessions) happen outside this component. */
export default function SiteNav() {
  const pathname = usePathname();
  const router = useRouter();
  const [signedIn, setSignedIn] = useState<boolean | null>(null);

  useEffect(() => {
    let cancelled = false;
    api("/auth/me")
      .then(() => !cancelled && setSignedIn(true))
      .catch(() => !cancelled && setSignedIn(false));
    return () => { cancelled = true; };
  }, [pathname]);

  async function signOut() {
    await post("/auth/logout").catch(() => {});
    setSignedIn(false);
    router.push("/login");
  }

  // Until the check finishes, render nothing rather than flash the wrong links
  if (signedIn === null) return <nav className="mono-links" />;

  return (
    <nav className="mono-links">
      {signedIn ? (
        <>
          <Link href="/dashboard">My files</Link>
          <Link href="/trace">Trace</Link>
          <Link href="/reports">Reports</Link>
          <Link href="/settings">Profile</Link>
          <Link href="/account">Account</Link>
          <button className="nav-link" onClick={signOut}>Sign out</button>
        </>
      ) : (
        <>
          <Link href="/login">Sign in</Link>
          <Link href="/register">Register</Link>
        </>
      )}
    </nav>
  );
}
