"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { SoloShell } from "@/components/Brand";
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
    <SoloShell>
      <div className="stack-sm">
        <span className="label eyebrow">Email verification</span>
        <h1 className="h1">Confirm your email address</h1>
        <p className="lead">
          Confirming your address lets CyberShield email share links to your recipients in your name.
        </p>
      </div>

      {state.kind === "checking" && (
        <div className="callout">
          <p className="muted">Checking your link…</p>
        </div>
      )}

      {state.kind === "done" && (
        <>
          <div className="callout success">
            <p><b>Your email address is verified.</b></p>
            <p>CyberShield can now email share links on your behalf.</p>
          </div>
          <div className="row">
            <Link href="/dashboard" className="btn">Go to your files →</Link>
          </div>
        </>
      )}

      {state.kind === "error" && (
        <>
          <div className="callout alert">
            <p className="err">{state.message}</p>
            <p className="small muted">
              Links expire after 24 hours and only the newest one works. Sign in and use{" "}
              <b>Resend verification email</b> on your files page to get a new one.
            </p>
          </div>
          <div className="row">
            <Link href="/dashboard" className="btn secondary">Go to your files</Link>
          </div>
        </>
      )}
    </SoloShell>
  );
}
