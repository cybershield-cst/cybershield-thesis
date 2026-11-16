"use client";

import { useState } from "react";
import { post } from "@/lib/api";
import { useEmailVerified } from "@/lib/emailVerification";

/** Shown to accounts whose email address isn't verified yet, with a resend button. */
export default function VerifyEmailBanner() {
  const verified = useEmailVerified();
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (verified !== false) return null;

  async function resend() {
    setBusy(true);
    setStatus(null);
    try {
      const r = await post<{ verified: boolean; sent: boolean }>("/auth/verify-email/resend");
      setStatus(r.verified ? "Your email address is already verified. Reload the page." : "Sent. Check your inbox for the new link.");
    } catch (err) {
      setStatus((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="callout stack verify-email-banner" role="status" style={{ marginTop: 12 }}>
      <span>
        <b>Confirm your email address.</b> We emailed you a link when you signed up. Until you open it, share links
        can&apos;t be emailed to recipients for you; you can still create links and send them yourself.
      </span>
      <div className="row">
        <button className="secondary small" onClick={resend} disabled={busy}>
          {busy ? "Sending…" : "Resend verification email"}
        </button>
        {status && <span className="muted small-print">{status}</span>}
      </div>
    </div>
  );
}
