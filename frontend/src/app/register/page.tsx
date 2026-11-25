"use client";

import Link from "next/link";
import QRCode from "qrcode";
import { useState } from "react";
import { AuthShell } from "@/components/Brand";
import RecoveryCodes from "@/components/RecoveryCodes";
import Turnstile, { useTurnstile } from "@/components/Turnstile";
import { post } from "@/lib/api";

function TwoFactorSetupView({
  qr,
  secret,
  codes,
  recoveryKey,
  email,
  saved,
  onSavedChange,
}: {
  qr: string;
  secret: string | null;
  codes: string[];
  recoveryKey: string;
  email: string;
  saved: boolean;
  onSavedChange: (v: boolean) => void;
}) {
  return (
    <AuthShell
      artLabel="Two-factor"
      artTitle="Two keys, never one."
      artText="Your password plus your phone. If you ever lose both, your recovery key is the only way back in."
      artPoints={[
        "Shown once. We can't show it again",
        "Store codes somewhere offline",
        "Each recovery code works one time",
      ]}
    >
      <div className="steps" aria-hidden="true">
        <i className="on" />
        <i className="on" />
      </div>

      <div className="titles">
        <span className="label eyebrow">Two-factor</span>
        <h1 className="h1">Set up your authenticator</h1>
      </div>

      <div className="callout alert">
        <p><b>Everything on this page is shown only once.</b></p>
        <p>Save it before you continue.</p>
      </div>

      <div className="stack">
        <h2 className="h3">1. Scan the QR code</h2>
        <p className="small muted">
          Use Google Authenticator, 1Password or similar. You&apos;ll enter its 6-digit code every time you sign in.
        </p>
        <div className="qr-row">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img className="qr-img" src={qr} alt="Authenticator QR code" width={168} height={168} />
          <div className="stack-sm">
            <span className="small muted">Or enter the key manually:</span>
            <code className="code-box">{secret}</code>
          </div>
        </div>
      </div>

      <div className="stack">
        <h2 className="h3">2. Save your recovery key and codes</h2>
        <p className="small muted">
          The <b>recovery key</b> resets a forgotten password without losing your files. Each <b>recovery code</b> signs you in once if you lose your phone.
        </p>
        <RecoveryCodes codes={codes} recoveryKey={recoveryKey} email={email} />
        <label className="check">
          <input type="checkbox" checked={saved} onChange={(e) => onSavedChange(e.target.checked)} />
          <span>I&apos;ve saved my recovery key and codes</span>
        </label>
      </div>

      {saved ? (
        <Link href="/login" className="btn block">Continue to sign in →</Link>
      ) : (
        <span className="small muted">Save your recovery key and codes to continue.</span>
      )}
    </AuthShell>
  );
}

export default function RegisterPage() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [qr, setQr] = useState<string | null>(null);
  const [secret, setSecret] = useState<string | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const [recoveryKey, setRecoveryKey] = useState("");
  const [email, setEmail] = useState("");
  const [saved, setSaved] = useState(false);
  const turnstile = useTurnstile("register");

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (form.get("password") !== form.get("confirm")) return setError("Passwords do not match");
    setBusy(true);
    setError(null);
    try {
      const r = await turnstile.withToken((options) =>
        post<{ otpauth_uri: string; recovery_codes: string[]; recovery_key: string }>(
          "/auth/register",
          {
            email: form.get("email"),
            password: form.get("password"),
          },
          options
        )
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
      <TwoFactorSetupView
        qr={qr}
        secret={secret}
        codes={codes}
        recoveryKey={recoveryKey}
        email={email}
        saved={saved}
        onSavedChange={setSaved}
      />
    );
  }

  return (
    <AuthShell
      artLabel="New account"
      artTitle="Every copy carries a name."
      artText="Store your photos encrypted. Share proofs watermarked to each recipient. If one leaks, find out who."
      artPoints={[
        "Every file is encrypted with its own key",
        "Two-factor sign-in from day one",
        "Invisible forensic watermark on every delivery",
      ]}
    >
      <div className="steps" aria-hidden="true">
        <i className="on" />
        <i />
      </div>

      <div className="titles">
        <span className="label eyebrow">New account</span>
        <h1 className="h1">Create account</h1>
      </div>

      <form className="stack" method="post" action="#" onSubmit={submit}>
        <label className="field">
          <span>Email</span>
          <input className="input" name="email" type="email" required autoComplete="email" />
        </label>
        <label className="field">
          <span>Password (12+ characters)</span>
          <input className="input" name="password" type="password" required minLength={12} autoComplete="new-password" />
        </label>
        <label className="field">
          <span>Confirm password</span>
          <input className="input" name="confirm" type="password" required autoComplete="new-password" />
        </label>
        <p className="small muted">
          By creating an account you agree to the <Link href="/terms">Terms of Service</Link>.
        </p>
        {error && <p className="error">{error}</p>}
        <Turnstile {...turnstile.widgetProps} />
        <button className="btn block" disabled={busy || !turnstile.canSubmit}>
          {busy ? "Creating…" : turnstile.label("Create account")}
        </button>
      </form>

      <p className="small muted">
        Already registered? <Link href="/login">Sign in</Link>
      </p>
    </AuthShell>
  );
}
