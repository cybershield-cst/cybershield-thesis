"use client";

import Link from "next/link";
import QRCode from "qrcode";
import { useState } from "react";
import RecoveryCodes from "@/components/RecoveryCodes";
import Turnstile from "@/components/Turnstile";
import { post } from "@/lib/api";

export default function RegisterPage() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [qr, setQr] = useState<string | null>(null);
  const [secret, setSecret] = useState<string | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const [recoveryKey, setRecoveryKey] = useState("");
  const [email, setEmail] = useState("");
  const [saved, setSaved] = useState(false);
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (form.get("password") !== form.get("confirm")) return setError("Passwords do not match");
    setBusy(true);
    setError(null);
    try {
      const r = await post<{ otpauth_uri: string; recovery_codes: string[]; recovery_key: string }>(
        "/auth/register",
        {
          email: form.get("email"),
          password: form.get("password"),
        },
        turnstileToken ? { headers: { "cf-turnstile-response": turnstileToken } } : undefined
      );
      setEmail(String(form.get("email")));
      setCodes(r.recovery_codes ?? []);
      setRecoveryKey(r.recovery_key ?? "");
      setQr(await QRCode.toDataURL(r.otpauth_uri, { margin: 1, width: 220 }));
      setSecret(new URL(r.otpauth_uri).searchParams.get("secret"));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (qr) {
    return (
      <main>
        <span className="eyebrow">Two-factor</span>
        <h1>Set up your authenticator</h1>
        <p className="muted">Everything on this page is shown only once. Save it before you continue.</p>
        <div className="auth-pair">
          <section className="stack">
            <h2 style={{ margin: 0 }}>1. Scan the QR code</h2>
            <p className="muted" style={{ margin: 0 }}>
              Use Google Authenticator, 1Password or similar. You&apos;ll enter its 6-digit code every time you sign in.
            </p>
            <div className="card stack" style={{ alignItems: "center" }}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={qr} alt="Authenticator QR code" width={220} height={220} />
              <span className="muted">Or enter the key manually:</span>
              <code className="link">{secret}</code>
            </div>
          </section>
          <section className="stack">
            <h2 style={{ margin: 0 }}>2. Save your recovery key and codes</h2>
            <p className="muted" style={{ margin: 0 }}>
              The <b>recovery key</b> resets a forgotten password without losing your files. Each <b>recovery code</b>
              signs you in once if you lose your phone. Keep them somewhere safe, like a password manager: we can&apos;t
              show them again or recover them for you.
            </p>
            <div className="card stack">
              <RecoveryCodes codes={codes} recoveryKey={recoveryKey} email={email} />
            </div>
            <label className="row" style={{ alignItems: "center", gap: 8 }}>
              <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} style={{ width: "auto" }} />
              I&apos;ve saved my recovery key and codes
            </label>
            <p style={{ margin: 0 }}>
              {saved
                ? <Link href="/login" className="button">Continue to sign in →</Link>
                : <span className="muted">Save your recovery key and codes to continue.</span>}
            </p>
          </section>
        </div>
      </main>
    );
  }

  return (
    <main className="auth-split">
      <div className="auth-intro">
        <span className="eyebrow">New account</span>
        <h1>Create account</h1>
        <p className="muted">
          Store your photos encrypted and deliver traceable copies to clients. Next, you&apos;ll set up an
          authenticator app and get a recovery key and 10 recovery codes.
        </p>
        <ul className="auth-points">
          <li>Every file gets its own AES-256 key</li>
          <li>Two-factor sign-in from day one</li>
          <li>Invisible forensic watermark on every delivery</li>
        </ul>
      </div>
      <div className="auth-panel">
      <form className="card stack" method="post" action="#" onSubmit={submit}>
        <label>Email<input name="email" type="email" required autoComplete="email" /></label>
        <label>
          Password (12+ characters)
          <input name="password" type="password" required minLength={12} autoComplete="new-password" />
        </label>
        <label>Confirm password<input name="confirm" type="password" required autoComplete="new-password" /></label>
        {error && <p className="error">{error}</p>}
        <Turnstile onVerify={(t) => setTurnstileToken(t)} onExpire={() => setTurnstileToken(null)} />
        <button disabled={busy}>{busy ? "Creating…" : "Create account"}</button>
      </form>
      <p className="muted">Already registered? <Link href="/login">Sign in</Link></p>
      </div>
    </main>
  );
}
