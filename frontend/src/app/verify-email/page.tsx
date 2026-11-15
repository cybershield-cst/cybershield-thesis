"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { post } from "@/lib/api";

type State = { kind: "checking" } | { kind: "done" } | { kind: "error"; message: string };

// Link format: /verify-email/#<token>, emailed at sign-up. The fragment never reaches
// any server or log; the token is posted to the API once and dropped from the address bar.
export default function VerifyEmailPage() {
  const [state, setState] = useState<State>({ kind: "checking" });
  const started = useRef(false);

  useEffect(() => {
    // Once: React Strict Mode (next dev) runs effects twice, and the hash is cleared below
    if (started.current) return;
    started.current = true;
    const token = window.location.hash.slice(1);
    history.replaceState(null, "", "/verify-email/");
    if (!token) {
      setState({ kind: "error", message: "This link is incomplete. Open the link from the email again." });
      return;
    }
    post("/auth/verify-email", { token })
      .then(() => setState({ kind: "done" }))
      .catch((err) => setState({ kind: "error", message: (err as Error).message }));
  }, []);

  return (
    <main className="auth-split">
      <div className="auth-intro">
        <span className="eyebrow">Email verification</span>
        <h1>Confirm your email address</h1>
        <p className="muted">
          Confirming your address lets CyberShield email share links to your recipients in your name.
        </p>
      </div>
      <div className="auth-panel">
        <div className="card stack">
          {state.kind === "checking" && <p className="muted" style={{ margin: 0 }}>Checking your link…</p>}
          {state.kind === "done" && (
            <>
              <p className="note" style={{ margin: 0 }}>Your email address is verified.</p>
              <Link href="/dashboard" className="button" style={{ alignSelf: "flex-start" }}>Go to your files →</Link>
            </>
          )}
          {state.kind === "error" && (
            <>
              <p className="error" style={{ margin: 0 }}>{state.message}</p>
              <p className="muted small-print" style={{ margin: 0 }}>
                Links expire after 24 hours and only the newest one works. Sign in and use{" "}
                <b>Resend verification email</b> on your files page to get a new one.
              </p>
              <Link href="/dashboard" className="button secondary" style={{ alignSelf: "flex-start" }}>Go to your files</Link>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
