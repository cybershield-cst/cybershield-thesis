"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { PageHead } from "@/components/Brand";
import { announceDisplayName, api, apiRaw, ApiError, fileNameFrom, post, saveBlob } from "@/lib/api";
import { loginPath } from "@/lib/next";
import { AccountSkeleton } from "@/components/skeleton/Skeleton";
import VerifyEmailBanner from "@/components/VerifyEmailBanner";

type Account = { email: string; display_name: string | null; created_at: string; deactivated_at: string | null };

const fmt = (s: string) => new Date(s).toLocaleDateString(undefined, { dateStyle: "long" });

function isSessionExpired(err: unknown): boolean {
  if (!(err instanceof ApiError) || err.status !== 401) return false;
  return !/password|code/i.test(err.message);
}

export default function AccountPage() {
  const router = useRouter();
  const [acct, setAcct] = useState<Account | null>(null);
  const [error, setError] = useState<string | null>(null);

  const guard = useCallback(
    (err: unknown) => {
      if (isSessionExpired(err)) router.push(loginPath());
      else setError((err as Error).message);
    },
    [router],
  );

  useEffect(() => { api<Account>("/account").then(setAcct).catch(guard); }, [guard]);

  if (!acct) {
    return error ? (
      <main className="main">
        <div className="main-inner">
          <p className="error">{error}</p>
        </div>
      </main>
    ) : (
      <AccountSkeleton />
    );
  }

  return (
    <main className="main">
      <div className="main-inner">
        <PageHead eyebrow="Account" title="Account settings" />

        <VerifyEmailBanner />

        {acct.deactivated_at && (
          <div className="callout alert">
            <b>Your account is deactivated</b> (since {fmt(acct.deactivated_at)}). Share links don&apos;t work and nothing
            can be shared until you reactivate below.
          </div>
        )}

        <div>
          <NameSection acct={acct} onSaved={setAcct} />
          <PasswordSection />
          <ExportSection onError={guard} />
          <DeactivateSection acct={acct} onChanged={setAcct} />
          <DeleteSection onDeleted={() => { router.push("/"); router.refresh(); }} />
        </div>
      </div>
    </main>
  );
}

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  async function run(fn: () => Promise<string | void>) {
    setBusy(true); setError(null); setNote(null);
    try {
      const msg = await fn();
      if (msg) setNote(msg);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, note, run };
}

function Feedback({ error, note }: { error: string | null; note: string | null }) {
  return (
    <>
      {error && <p className="error">{error}</p>}
      {note && <p className="ok">{note}</p>}
    </>
  );
}

function NameSection({ acct, onSaved }: { acct: Account; onSaved: (a: Account) => void }) {
  const [name, setName] = useState(acct.display_name ?? "");
  const { busy, error, note, run } = useAction();
  return (
    <section className="section">
      <header>
        <h2 className="h2">Your name</h2>
        <p>Shown to people you share with.</p>
      </header>
      <div className="body">
        <form
          className="inline-action"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              const updated = await api<Account>("/account", { method: "PATCH", body: JSON.stringify({ display_name: name }) });
              onSaved(updated);
              announceDisplayName(updated.display_name);
              return "Saved.";
            });
          }}
        >
          <input
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={100}
            placeholder="Your name"
          />
          <button className="btn secondary" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
        </form>
        <Feedback error={error} note={note} />
      </div>
    </section>
  );
}

function PasswordSection() {
  const { busy, error, note, run } = useAction();
  return (
    <section className="section">
      <header>
        <h2 className="h2">Change password</h2>
        <p>Signs out every other device.</p>
      </header>
      <div className="body">
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            if (f.get("new_password") !== f.get("confirm")) return run(async () => { throw new Error("New passwords don't match"); });
            const form = e.currentTarget;
            run(async () => {
              const r = await post<{ other_sessions_ended: number }>("/account/password", {
                current_password: f.get("current_password"),
                new_password: f.get("new_password"),
                code: f.get("code"),
              });
              form.reset();
              return `Password changed.${r.other_sessions_ended ? ` Signed out ${r.other_sessions_ended} other session(s).` : ""}`;
            });
          }}
        >
          <label className="field">
            <span>Current password</span>
            <input className="input" name="current_password" type="password" required autoComplete="current-password" />
          </label>
          <div className="grid-2">
            <label className="field">
              <span>New password (12+ characters)</span>
              <input className="input" name="new_password" type="password" required minLength={12} autoComplete="new-password" />
            </label>
            <label className="field">
              <span>Confirm new password</span>
              <input className="input" name="confirm" type="password" required autoComplete="new-password" />
            </label>
          </div>
          <label className="field" style={{ maxWidth: 200 }}>
            <span>Authenticator code</span>
            <input
              name="code"
              className="input mono-in"
              placeholder="123456"
              required
              inputMode="numeric"
              pattern="\d{6}"
              maxLength={6}
              autoComplete="one-time-code"
            />
          </label>
          <button className="btn" disabled={busy} style={{ alignSelf: "flex-start" }}>
            {busy ? "Changing…" : "Change password"}
          </button>
        </form>
        <Feedback error={error} note={note} />
      </div>
    </section>
  );
}

function ExportSection({ onError }: { onError: (e: unknown) => void }) {
  const { busy, error, note, run } = useAction();
  return (
    <section className="section">
      <header>
        <h2 className="h2">Download your data</h2>
        <p>A JSON file of your account details, share history and saved reports.</p>
      </header>
      <div className="body">
        <button
          type="button"
          className="btn secondary"
          disabled={busy}
          style={{ alignSelf: "flex-start" }}
          onClick={() =>
            run(async () => {
              try {
                const res = await apiRaw("/account/export");
                saveBlob(await res.blob(), fileNameFrom(res, "cybershield-data.json"));
                return "Downloaded.";
              } catch (err) {
                if (err instanceof ApiError && err.status === 401) return onError(err);
                throw err;
              }
            })
          }
        >
          {busy ? "Preparing…" : "Download your data"}
        </button>
        <Feedback error={error} note={note} />
      </div>
    </section>
  );
}

function DeactivateSection({ acct, onChanged }: { acct: Account; onChanged: (a: Account) => void }) {
  const { busy, error, note, run } = useAction();
  const [password, setPassword] = useState("");
  if (acct.deactivated_at) {
    return (
      <section className="section">
        <header>
          <h2 className="h2">Reactivate account</h2>
          <p>Your existing share links start working again and you can share new files.</p>
        </header>
        <div className="body">
          <button
            type="button"
            className="btn"
            disabled={busy}
            style={{ alignSelf: "flex-start" }}
            onClick={() =>
              run(async () => {
                onChanged(await post<Account>("/account/reactivate"));
                return "Reactivated.";
              })
            }
          >
            {busy ? "Reactivating…" : "Reactivate"}
          </button>
          <Feedback error={error} note={note} />
        </div>
      </section>
    );
  }
  return (
    <section className="section danger-zone">
      <header>
        <h2 className="h2">Deactivate account</h2>
        <p>Your share links stop working. Nothing is deleted. You can reactivate any time.</p>
      </header>
      <div className="body">
        <form
          className="inline-action"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              onChanged(await post<Account>("/account/deactivate", { password }));
              setPassword("");
              return "Account deactivated.";
            });
          }}
        >
          <input
            className="input"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            placeholder="Your password"
            autoComplete="current-password"
          />
          <button className="btn danger" disabled={busy}>{busy ? "Deactivating…" : "Deactivate"}</button>
        </form>
        <Feedback error={error} note={note} />
      </div>
    </section>
  );
}

function DeleteSection({ onDeleted }: { onDeleted: () => void }) {
  const { busy, error, run } = useAction();
  const [agree, setAgree] = useState(false);
  const [phrase, setPhrase] = useState("");
  const ready = agree && phrase.trim() === "DELETE";
  return (
    <section className="section danger-zone">
      <header>
        <h2 className="h2">Delete account</h2>
        <p>Permanently deletes your vault, keys and every share. This can&apos;t be undone.</p>
      </header>
      <div className="body">
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            run(async () => {
              await post("/account/delete", {
                password: f.get("password"),
                code: f.get("code"),
                confirm_erasure: agree,
                confirm_text: phrase,
              });
              onDeleted();
            });
          }}
        >
          <div className="grid-2">
            <label className="field">
              <span>Type DELETE to confirm</span>
              <input
                value={phrase}
                onChange={(e) => setPhrase(e.target.value)}
                placeholder="DELETE"
                className="input mono-in"
              />
            </label>
            <label className="field">
              <span>Password</span>
              <input className="input" name="password" type="password" required autoComplete="current-password" />
            </label>
          </div>
          <label className="field" style={{ maxWidth: 200 }}>
            <span>Authenticator code</span>
            <input
              className="input mono-in"
              name="code"
              placeholder="123456"
              required
              inputMode="numeric"
              pattern="\d{6}"
              maxLength={6}
              autoComplete="one-time-code"
            />
          </label>
          <label className="check">
            <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
            <span>I understand all my data will be permanently erased (de-identified delivery logs stay for leak tracing).</span>
          </label>
          <button className="btn danger-solid" disabled={!ready || busy} style={{ alignSelf: "flex-start" }}>
            {busy ? "Erasing…" : "Delete account"}
          </button>
        </form>
        {error && <p className="error">{error}</p>}
      </div>
    </section>
  );
}
