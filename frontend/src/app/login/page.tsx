"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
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
      let r: { mfa_token: string };
      try {
        r = await post<{ mfa_token: string }>(
          "/auth/login",
          {
            email: form.get("email"),
            password: form.get("password"),
          },
          turnstile.requestOptions
        );
      } finally {
        // Tokens are single-use: the next attempt (or a return from the MFA step) needs a fresh one
        turnstile.reset();
      }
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
      await post("/auth/mfa/verify", useRecovery
        ? { mfa_token: mfaToken, recovery_code: recovery }
        : { mfa_token: mfaToken, code });
      router.push("/dashboard");
    });
  }

  return (
    <main className="auth-split">
      <div className="auth-intro">
        <span className="eyebrow">{mfaToken === null ? "Step 1 of 2" : "Step 2 of 2"}</span>
        <h1>Sign in</h1>
        <p className="muted">
          {mfaToken === null
            ? "Your password unlocks your encryption key for this session. It never leaves the server's memory."
            : "Enter the code from your authenticator app. Lost your phone? Use one of the recovery codes you saved when you signed up."}
        </p>
      </div>
      <div className="auth-panel">
      {mfaToken === null ? (
        // Distinct keys: without them React reuses the email <input> as the code
        // <input>, carrying the typed email over into the code field
        <form key="password" className="card stack" method="post" action="#" onSubmit={submitPassword}>
          <label>Email<input name="email" type="email" required autoComplete="username" /></label>
          <label>Password<input name="password" type="password" required autoComplete="current-password" /></label>
          {error && <p className="error">{error}</p>}
          <Turnstile {...turnstile.widgetProps} />
          <button disabled={busy || !turnstile.token}>{busy ? "Checking…" : "Continue"}</button>
          <Link href="/reset-password" className="small-print" style={{ alignSelf: "flex-start" }}>Forgot password?</Link>
        </form>
      ) : (
        <form key="code" className="card stack" method="post" action="#" onSubmit={submitCode}>
          {/* For password managers: on a multi-step sign-in they autofill the saved
              username into the first text box they find. Give them this one, so they
              leave the code box alone. */}
          <input
            className="visually-hidden" type="email" name="username" autoComplete="username"
            value={email} readOnly tabIndex={-1} aria-hidden="true"
          />
          {useRecovery ? (
            <label key="recovery">
              Recovery code
              <input
                name="recovery_code" className="code" required autoFocus autoComplete="off"
                placeholder="XXXXX-XXXXX" maxLength={16} spellCheck={false}
                value={recovery} onChange={(e) => setRecovery(e.target.value.toUpperCase())}
              />
            </label>
          ) : (
            <label key="totp">
              6-digit code from your authenticator app
              <input
                name="code" className="code" required autoFocus inputMode="numeric"
                pattern="\d{6}" maxLength={6} autoComplete="one-time-code"
                // Digits only, whatever autofill tries to put here
                value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
              />
            </label>
          )}
          {error && <p className="error">{error}</p>}
          <button disabled={busy}>{busy ? "Verifying…" : "Sign in"}</button>
          <button type="button" className="link-button" onClick={() => { setUseRecovery(!useRecovery); setError(null); }}>
            {useRecovery ? "Use authenticator code instead" : "Lost your phone? Use a recovery code"}
          </button>
          <button type="button" className="secondary" onClick={() => setMfaToken(null)}>Back</button>
        </form>
      )}
      <p className="muted">No account? <Link href="/register">Create one</Link></p>
      </div>
    </main>
  );
}
