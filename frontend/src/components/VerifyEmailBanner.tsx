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
    <div className="banner verify-email-banner" role="status">
      <div className="banner-text">
        <span>
          <b>Confirm your email</b> so CyberShield can email share links for you.
        </span>
        {status && <div className="small">{status}</div>}
      </div>
      <button type="button" className="btn secondary small" onClick={resend} disabled={busy}>
        {busy ? "Sending…" : "Resend email"}
      </button>
    </div>
  );
}
