"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { PageHead } from "@/components/Brand";
import { api, apiRaw, ApiError, fileNameFrom, post, saveBlob } from "@/lib/api";
import { AccountSkeleton } from "@/components/skeleton/Skeleton";
import VerifyEmailBanner from "@/components/VerifyEmailBanner";

type Account = { email: string; display_name: string | null; created_at: string; deactivated_at: string | null };

const fmt = (s: string) => new Date(s).toLocaleDateString(undefined, { dateStyle: "long" });

export default function AccountPage() {
  const router = useRouter();
  const [acct, setAcct] = useState<Account | null>(null);
  const [error, setError] = useState<string | null>(null);

  const guard = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401 && !String((err as Error).message).match(/password|code/i)) router.push("/login");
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
        <PageHead
          eyebrow="Account"
          title="Account settings"
          lead={
            <>
              Signed in as <b>{acct.email}</b> · member since {fmt(acct.created_at)}. Your photo credit and AI terms are on{" "}
              <Link href="/settings">Profile</Link>.
            </>
          }
        />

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
              onSaved(await api<Account>("/account", { method: "PATCH", body: JSON.stringify({ display_name: name }) }));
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
        <p>Your files stay readable: your encryption key is re-secured with the new password. Other devices are signed out.</p>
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
          <label className="field" style={{ maxWidth: 220 }}>
            <span>Authenticator code</span>
            <input
              name="code"
              className="input mono-in"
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
        <p>
          A JSON file with everything we hold about you: account, profile, folders, file list, shares, deliveries and your
          saved reports (GDPR Articles 15 and 20). Your photos themselves can be downloaded from My files. Security secrets
          aren&apos;t included.
        </p>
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
          {busy ? "Preparing…" : "Download my data"}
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
        <p>
          A reversible pause: all your share links stop working and nothing can be shared, but your files and settings are
          kept. You can still sign in and reactivate at any time.
        </p>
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
        <p>This <b>permanently erases</b> your account and cannot be undone.</p>
      </header>
      <div className="body">
        <ul className="erase-list">
          <li>all your files, and their encrypted copies in storage</li>
          <li>every share and link (your recipients&apos; links stop working)</li>
          <li>your folders and saved trace reports</li>
          <li>your account, profile and settings</li>
        </ul>
        <p className="small muted">
          Records of the copies you delivered are kept, not deleted, but your account, your recipients&apos; emails and
          the file names are removed from them. What remains (watermark IDs, sizes, dates and internal file and share
          references) is de-identified, not anonymous, and is kept so that leak evidence other accounts rely on stays
          intact. People who delivered files to you keep their own records of those deliveries. Consider{" "}
          <b>Download your data</b> first.
        </p>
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
          <label className="check">
            <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
            <span>I understand all my data will be permanently erased</span>
          </label>
          <label className="field" style={{ maxWidth: 220 }}>
            <span>Type DELETE to confirm</span>
            <input
              value={phrase}
              onChange={(e) => setPhrase(e.target.value)}
              placeholder="DELETE"
              className="input mono-in"
            />
          </label>
          <div className="grid-2">
            <label className="field">
              <span>Password</span>
              <input className="input" name="password" type="password" required autoComplete="current-password" />
            </label>
            <label className="field">
              <span>Authenticator code</span>
              <input
                className="input mono-in"
                name="code"
                required
                inputMode="numeric"
                pattern="\d{6}"
                maxLength={6}
                autoComplete="one-time-code"
              />
            </label>
          </div>
          <button className="btn danger-solid" disabled={!ready || busy} style={{ alignSelf: "flex-start" }}>
            {busy ? "Erasing…" : "Delete my account and erase my data"}
          </button>
        </form>
        {error && <p className="error">{error}</p>}
      </div>
    </section>
  );
}
