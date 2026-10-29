"use client";

import Link from "next/link";
import { useState } from "react";
import Turnstile from "@/components/Turnstile";
import { post } from "@/lib/api";

/** Forgotten password: the recovery key saved at sign-up re-secures the account's
 *  encryption key under a new password, so no files are lost. */
export default function ResetPasswordPage() {
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get("new_password") !== f.get("confirm")) return setError("New passwords don't match");
    setBusy(true);
    setError(null);
    try {
      await post(
        "/auth/password-reset",
        {
          email: f.get("email"),
          recovery_key: f.get("recovery_key"),
          new_password: f.get("new_password"),
          ...(useRecoveryCode ? { recovery_code: f.get("recovery_code") } : { code }),
        },
        turnstileToken ? { headers: { "cf-turnstile-response": turnstileToken } } : undefined
      );
      setDone(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-split">
      <div className="auth-intro">
        <span className="eyebrow">Account recovery</span>
        <h1>Reset your password</h1>
        <p className="muted">
          Use the recovery key you saved when you created your account. Your files stay readable: your encryption key
          is re-secured with the new password.
        </p>
        <ul className="auth-points">
          <li>You also need your authenticator, or one of your recovery codes</li>
          <li>All devices are signed out afterwards</li>
          <li>Without the recovery key, a forgotten password can&apos;t be reset. Your files are encrypted with it.</li>
        </ul>
      </div>
      <div className="auth-panel">
        {done ? (
          <div className="card stack">
            <p className="note" style={{ margin: 0 }}>Your password has been changed. Your recovery key still works for next time.</p>
            <Link href="/login" className="button" style={{ alignSelf: "flex-start" }}>Sign in →</Link>
          </div>
        ) : (
          <form className="card stack" method="post" action="#" onSubmit={submit}>
            <label>Email<input name="email" type="email" required autoComplete="username" /></label>
            <label>
              Recovery key
              <input name="recovery_key" className="code" required autoComplete="off" spellCheck={false}
                placeholder="XXXXX-XXXXX-XXXXX-XXXXX-XXXXX-XXXXX" maxLength={64}
                onChange={(e) => { e.target.value = e.target.value.toUpperCase(); }} />
            </label>
            {useRecoveryCode ? (
              <label key="recovery">
                Recovery code
                <input name="recovery_code" className="code" required autoComplete="off" spellCheck={false}
                  placeholder="XXXXX-XXXXX" maxLength={16}
                  onChange={(e) => { e.target.value = e.target.value.toUpperCase(); }} />
              </label>
            ) : (
              <label key="totp">
                6-digit code from your authenticator app
                <input name="code" className="code" required inputMode="numeric" pattern="\d{6}" maxLength={6}
                  autoComplete="one-time-code" value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} />
              </label>
            )}
            <button type="button" className="link-button" onClick={() => { setUseRecoveryCode(!useRecoveryCode); setError(null); }}>
              {useRecoveryCode ? "Use authenticator code instead" : "Lost your phone too? Use a recovery code"}
            </button>
            <label>New password (12+ characters)<input name="new_password" type="password" required minLength={12} autoComplete="new-password" /></label>
            <label>Confirm new password<input name="confirm" type="password" required minLength={12} autoComplete="new-password" /></label>
            {error && <p className="error">{error}</p>}
            <Turnstile onVerify={(t) => setTurnstileToken(t)} onExpire={() => setTurnstileToken(null)} />
            <button disabled={busy}>{busy ? "Resetting…" : "Reset password"}</button>
          </form>
        )}
        <p className="muted">Remembered it? <Link href="/login">Sign in</Link></p>
      </div>
    </main>
  );
}
