"use client";

import Link from "next/link";
import { useState } from "react";
import { AuthShell } from "@/components/Brand";
import Turnstile, { useTurnstile } from "@/components/Turnstile";
import { post } from "@/lib/api";

function ResetSuccessView() {
  return (
    <div className="stack">
      <div className="callout success">
        <p>Your password has been changed. Your recovery key still works for next time.</p>
      </div>
      <Link href="/login" className="btn block">Sign in →</Link>
    </div>
  );
}

function SecondFactorField({
  useRecoveryCode,
  code,
  onCodeChange,
}: {
  useRecoveryCode: boolean;
  code: string;
  onCodeChange: (next: string) => void;
}) {
  if (useRecoveryCode) {
    return (
      <label key="recovery" className="field">
        <span>Recovery code</span>
        <input
          name="recovery_code"
          className="input code"
          required
          autoComplete="off"
          spellCheck={false}
          placeholder="XXXXX-XXXXX"
          maxLength={16}
          // Shown in capitals without rewriting the value: rewriting it on every keystroke
          // moves the cursor and repeats letters with some Android keyboards. The server
          // ignores case and separators.
          style={{ textTransform: "uppercase" }}
        />
      </label>
    );
  }
  return (
    <label key="totp" className="field">
      <span>6-digit code from your authenticator app</span>
      <input
        name="code"
        className="input code"
        required
        inputMode="numeric"
        pattern="\d{6}"
        autoComplete="one-time-code"
        value={code}
        onChange={(e) => onCodeChange(e.target.value.replace(/\D/g, "").slice(0, 6))}
      />
    </label>
  );
}

function ResetPasswordForm({
  useRecoveryCode,
  code,
  error,
  busy,
  turnstile,
  onCodeChange,
  onToggleRecoveryCode,
  onSubmit,
}: {
  useRecoveryCode: boolean;
  code: string;
  error: string | null;
  busy: boolean;
  turnstile: ReturnType<typeof useTurnstile>;
  onCodeChange: (next: string) => void;
  onToggleRecoveryCode: () => void;
  onSubmit: (e: React.FormEvent<HTMLFormElement>) => void;
}) {
  return (
    <form className="stack" method="post" action="#" onSubmit={onSubmit}>
      <div className="callout alert">
        <p className="small">
          Without your recovery key, a forgotten password cannot be reset.
        </p>
      </div>
      <label className="field">
        <span>Email</span>
        <input className="input" name="email" type="email" required autoComplete="username" />
      </label>
      <label className="field">
        <span>Recovery key</span>
        <input
          name="recovery_key"
          className="input mono-in"
          required
          autoComplete="off"
          spellCheck={false}
          placeholder="XXXXX-XXXXX-XXXXX-XXXXX-XXXXX-XXXXX"
          maxLength={64}
          style={{ textTransform: "uppercase" }}
        />
      </label>
      <SecondFactorField useRecoveryCode={useRecoveryCode} code={code} onCodeChange={onCodeChange} />
      <button type="button" className="link-button" onClick={onToggleRecoveryCode}>
        {useRecoveryCode ? "Use authenticator code instead" : "Lost your phone too? Use a recovery code"}
      </button>
      <div className="grid-2">
        <label className="field">
          <span>New password (12+ characters)</span>
          <input className="input" name="new_password" type="password" required minLength={12} autoComplete="new-password" />
        </label>
        <label className="field">
          <span>Confirm new password</span>
          <input className="input" name="confirm" type="password" required minLength={12} autoComplete="new-password" />
        </label>
      </div>
      {error && <p className="error">{error}</p>}
      <Turnstile {...turnstile.widgetProps} />
      <button className="btn block" disabled={busy || !turnstile.canSubmit}>
        {busy ? "Resetting…" : turnstile.label("Reset password")}
      </button>
    </form>
  );
}

/** Forgotten password: the recovery key saved at sign-up re-secures the account's
 *  encryption key under a new password, so no files are lost. */
export default function ResetPasswordPage() {
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const turnstile = useTurnstile("password_reset");

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get("new_password") !== f.get("confirm")) return setError("New passwords don't match");
    setBusy(true);
    setError(null);
    try {
      const upper = (name: string) => String(f.get(name) ?? "").toUpperCase();
      const proofField = useRecoveryCode ? { recovery_code: upper("recovery_code") } : { code };
      await turnstile.withToken((options) =>
        post(
          "/auth/password-reset",
          {
            email: f.get("email"),
            recovery_key: upper("recovery_key"),
            new_password: f.get("new_password"),
            ...proofField,
          },
          options
        )
      );
      setDone(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell
      artLabel="Account recovery"
      artTitle="Locked out? Not lost."
      artText="Your files are encrypted with a key derived from your credentials and recovery key, so that's what gets you back in."
      artPoints={[
        "You also need your authenticator, or one of your recovery codes",
        "All devices are signed out afterwards",
        "Without the recovery key, a forgotten password can't be reset",
      ]}
    >
      <div className="titles">
        <span className="label eyebrow">Account recovery</span>
        <h1 className="h1">Reset your password</h1>
      </div>

      {done ? (
        <ResetSuccessView />
      ) : (
        <ResetPasswordForm
          useRecoveryCode={useRecoveryCode}
          code={code}
          error={error}
          busy={busy}
          turnstile={turnstile}
          onCodeChange={setCode}
          onToggleRecoveryCode={() => {
            setUseRecoveryCode(!useRecoveryCode);
            setError(null);
          }}
          onSubmit={submit}
        />
      )}

      <p className="small muted">
        Remembered it? <Link href="/login">Sign in</Link>
      </p>
    </AuthShell>
  );
}
