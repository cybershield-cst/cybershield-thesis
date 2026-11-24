"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthShell } from "@/components/Brand";
import Turnstile, { useTurnstile } from "@/components/Turnstile";
import { post } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [recovery, setRecovery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const turnstile = useTurnstile("login");

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function submitPassword(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    run(async () => {
      const r = await turnstile.withToken((options) =>
        post<{ mfa_token: string }>(
          "/auth/login",
          {
            email: form.get("email"),
            password: form.get("password"),
          },
          options
        )
      );
      setEmail(String(form.get("email")));
      setCode("");
      setRecovery("");
      setUseRecovery(false);
      setMfaToken(r.mfa_token);
    });
  }

  function submitCode(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    run(async () => {
      await post(
        "/auth/mfa/verify",
        useRecovery ? { mfa_token: mfaToken, recovery_code: recovery } : { mfa_token: mfaToken, code }
      );
      router.push("/dashboard");
    });
  }

  return (
    <AuthShell
      artLabel="Welcome back"
      artTitle="Your vault is waiting."
      artText={
        mfaToken === null
          ? "Your password unlocks your encryption key for this session. It never leaves the server's memory."
          : "Enter the code from your authenticator app. Lost your phone? Use one of the recovery codes you saved when you signed up."
      }
      artPoints={[
        "Every file is encrypted with its own key",
        "Two-factor sign-in from day one",
        "Invisible forensic watermark on every delivery",
      ]}
    >
      <div className="steps" aria-hidden="true">
        <i className="on" />
        <i className={mfaToken === null ? undefined : "on"} />
      </div>

      <div className="titles">
        <span className="label eyebrow">{mfaToken === null ? "Step 1 of 2" : "Step 2 of 2"}</span>
        <h1 className="h1">{mfaToken === null ? "Sign in" : "Enter your code"}</h1>
        {mfaToken !== null && (
          <p className="muted">
            {useRecovery
              ? "Enter one of the single-use recovery codes you saved at registration."
              : "Open your authenticator app and enter the 6-digit code for CyberShield."}
          </p>
        )}
      </div>

      {mfaToken === null ? (
        // Distinct keys: without them React reuses the email <input> as the code
        // <input>, carrying the typed email over into the code field
        <form key="password" className="stack" method="post" action="#" onSubmit={submitPassword}>
          <label className="field">
            <span>Email</span>
            <input className="input" name="email" type="email" required autoComplete="username" />
          </label>
          <label className="field">
            <span>Password</span>
            <input className="input" name="password" type="password" required autoComplete="current-password" />
          </label>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <Link href="/reset-password" className="small">
              Forgot password?
            </Link>
          </div>
          {error && <p className="error">{error}</p>}
          <Turnstile {...turnstile.widgetProps} />
          <button className="btn block" disabled={busy || !turnstile.canSubmit}>
            {busy ? "Checking…" : turnstile.label("Continue")}
          </button>
        </form>
      ) : (
        <form key="code" className="stack" method="post" action="#" onSubmit={submitCode}>
          {/* Hidden username input preserves browser password manager heuristics */}
          <input
            className="visually-hidden"
            type="email"
            name="username"
            autoComplete="username"
            value={email}
            readOnly
            tabIndex={-1}
            aria-hidden="true"
          />
          {useRecovery ? (
            <label key="recovery" className="field">
              <span>Recovery code</span>
              <input
                name="recovery_code"
                className="input code"
                required
                autoFocus
                autoComplete="off"
                placeholder="XXXXX-XXXXX"
                maxLength={16}
                spellCheck={false}
                value={recovery}
                onChange={(e) => setRecovery(e.target.value.toUpperCase())}
              />
            </label>
          ) : (
            <label key="totp" className="field">
              <span>6-digit code from your authenticator app</span>
              <input
                name="code"
                className="input code"
                required
                autoFocus
                inputMode="numeric"
                pattern="\d{6}"
                maxLength={6}
                autoComplete="one-time-code"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
              />
            </label>
          )}
          {error && <p className="error">{error}</p>}
          <button className="btn block" disabled={busy}>
            {busy ? "Verifying…" : "Sign in"}
          </button>
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setUseRecovery(!useRecovery);
              setError(null);
            }}
          >
            {useRecovery ? "Use authenticator code instead" : "Lost your phone? Use a recovery code"}
          </button>
          <button type="button" className="btn secondary" onClick={() => setMfaToken(null)}>
            Back
          </button>
        </form>
      )}

      <p className="small muted">
        No account? <Link href="/register">Create one</Link>
      </p>
    </AuthShell>
  );
}
