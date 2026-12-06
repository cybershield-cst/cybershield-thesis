"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { PageHead } from "@/components/Brand";
import { api, ApiError } from "@/lib/api";
import { loginPath } from "@/lib/next";
import { AccountSkeleton } from "@/components/skeleton/Skeleton";

type Use = "allowed" | "notAllowed";
export type Profile = {
  creator_name: string | null;
  copyright_notice: string | null;
  website: string | null;
  ai_training: Use;
  ai_generative_training: Use;
  ai_inference: Use;
  data_mining: Use;
  ai_policy_url: string | null;
  report_recipient: "full" | "masked" | "hidden";
  report_show_file_name: boolean;
  report_show_analyst: boolean;
};

const AI_USES: { key: keyof Profile; title: string; help: string }[] = [
  { key: "ai_generative_training", title: "Generative AI training", help: "Teaching image generators (e.g. Stable Diffusion, Midjourney) from your work." },
  { key: "ai_training", title: "Other AI / ML training", help: "Training any other machine-learning model, e.g. classifiers or recognition." },
  { key: "ai_inference", title: "AI inference", help: "Feeding your images into an AI system as input, e.g. to edit or describe them." },
  { key: "data_mining", title: "Other data mining", help: "Automated analysis or extraction that isn't AI training." },
];

export default function SettingsPage() {
  const router = useRouter();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Profile>("/auth/profile").then(setProfile).catch((err) => {
      if (err instanceof ApiError && err.status === 401) router.push(loginPath());
      else setError((err as Error).message);
    });
  }, [router]);

  const set = <K extends keyof Profile>(k: K, v: Profile[K]) => {
    setSaved(false);
    setProfile((p) => (p ? { ...p, [k]: v } : p));
  };

  async function save(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!profile) return;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      setProfile(await api<Profile>("/auth/profile", { method: "PUT", body: JSON.stringify(profile) }));
      setSaved(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!profile) return <SettingsFallback error={error} />;

  const name = profile.creator_name ?? "";
  const reservedCount = AI_USES.filter((u) => profile[u.key] === "notAllowed").length;
  const example = "client@example.com";
  const shown = profile.report_recipient === "full" ? example : profile.report_recipient === "masked" ? "c***@example.com" : "(not shown)";

  return (
    <main className="main">
      <div className="main-inner">
        <PageHead
          eyebrow="Profile"
          title="Your settings"
          lead="Applied to every photo you share from now on. Location and camera details are always removed."
        />

        {saved && (
          <div className="callout success" role="status">
            Saved. New downloads and reports use these settings.
          </div>
        )}

        <form onSubmit={save} className="stack">
          <CreditSection name={name} website={profile.website ?? ""} copyright={profile.copyright_notice ?? ""} onChange={set} />
          <AiSection profile={profile} reservedCount={reservedCount} onChange={set} />
          <ReportPrivacySection profile={profile} shown={shown} onChange={set} />

          {error && <p className="error">{error}</p>}
          <div className="row" style={{ gap: 16 }}>
            <button className="btn" disabled={busy}>{busy ? "Saving…" : "Save settings"}</button>
            <Link href="/dashboard" className="small">← Back to files</Link>
          </div>
        </form>
      </div>
    </main>
  );
}

function SettingsFallback({ error }: { error: string | null }) {
  if (error) {
    return (
      <main className="main">
        <div className="main-inner">
          <p className="error">{error}</p>
        </div>
      </main>
    );
  }
  return <AccountSkeleton loadingMessage="Loading settings…" />;
}

function CreditSection({
  name,
  website,
  copyright,
  onChange,
}: {
  name: string;
  website: string;
  copyright: string;
  onChange: <K extends keyof Profile>(k: K, v: Profile[K]) => void;
}) {
  return (
    <section className="section">
      <header>
        <h2 className="h2">Your credit</h2>
        <p>Written into every copy you share, as IPTC and C2PA metadata.</p>
      </header>
      <div className="body">
        <div className="grid-2">
          <label className="field">
            <span>Name or organisation (creator)</span>
            <input
              className="input"
              value={name}
              onChange={(e) => onChange("creator_name", e.target.value)}
              maxLength={200}
              placeholder="Ana Petrauskaitė"
            />
          </label>
          <label className="field">
            <span>Website</span>
            <input
              className="input"
              type="url"
              value={website}
              onChange={(e) => onChange("website", e.target.value)}
              maxLength={300}
              placeholder="https://your-site.com"
            />
          </label>
        </div>
        <label className="field">
          <span>Copyright notice</span>
          <input
            className="input"
            value={copyright}
            onChange={(e) => onChange("copyright_notice", e.target.value)}
            maxLength={500}
            placeholder={`© ${new Date().getFullYear()} ${name || "Your Name"}. All rights reserved.`}
          />
        </label>
      </div>
    </section>
  );
}

function AiSection({
  profile,
  reservedCount,
  onChange,
}: {
  profile: Profile;
  reservedCount: number;
  onChange: <K extends keyof Profile>(k: K, v: Profile[K]) => void;
}) {
  return (
    <section className="section">
      <header>
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <h2 className="h2">AI &amp; machine learning</h2>
          <span className={`badge ${reservedCount ? "failed" : "ready"}`}>
            {reservedCount === AI_USES.length ? "All reserved" : reservedCount ? `${reservedCount} of ${AI_USES.length} reserved` : "All allowed"}
          </span>
        </div>
        <p>
          Written into every shared copy as a machine-readable notice (IPTC &ldquo;Data Mining&rdquo;, TDMRep and C2PA
          Content Credentials). Under EU law (Directive 2019/790, Art. 4(3)) this reserves your rights against
          commercial text-and-data mining.
        </p>
      </header>
      <div className="body">
        <div className="ai-grid">
          {AI_USES.map((u) => (
            <div key={u.key} className="ai-row">
              <div>
                <b>{u.title}</b>
                <div className="small muted">{u.help}</div>
              </div>
              <div className="segmented" role="radiogroup" aria-label={u.title}>
                {(["notAllowed", "allowed"] as Use[]).map((v) => (
                  <button
                    type="button"
                    key={v}
                    role="radio"
                    aria-checked={profile[u.key] === v}
                    className={profile[u.key] === v ? "on" : ""}
                    onClick={() => onChange(u.key, v)}
                  >
                    {v === "notAllowed" ? "Reserved" : "Allowed"}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
        <label className="field">
          <span>AI licensing page (optional)</span>
          <input
            className="input"
            type="url"
            value={profile.ai_policy_url ?? ""}
            onChange={(e) => onChange("ai_policy_url", e.target.value)}
            maxLength={300}
            placeholder="https://your-site.com/ai-licensing"
          />
        </label>
        <p className="small muted">Where AI companies can ask to license your work. Included with the reservation.</p>
      </div>
    </section>
  );
}

function ReportPrivacySection({
  profile,
  shown,
  onChange,
}: {
  profile: Profile;
  shown: string;
  onChange: <K extends keyof Profile>(k: K, v: Profile[K]) => void;
}) {
  return (
    <section className="section">
      <header>
        <h2 className="h2">Shareable trace report</h2>
        <p>
          What the <b>simple report</b> reveals when you send it to someone else (a client, a platform, a lawyer).
          The full forensic report always includes everything: it&apos;s your own record.
        </p>
      </header>
      <div className="body">
        <div className="ai-grid">
          <div className="ai-row">
            <div>
              <b>Recipient&apos;s email</b>
              <div className="small muted">Shown as: <code className="mono">{shown}</code></div>
            </div>
            <div className="segmented" role="radiogroup" aria-label="Recipient's email">
              {(["full", "masked", "hidden"] as const).map((v) => (
                <button
                  type="button"
                  key={v}
                  role="radio"
                  aria-checked={profile.report_recipient === v}
                  className={profile.report_recipient === v ? "on" : ""}
                  onClick={() => onChange("report_recipient", v)}
                >
                  {v[0].toUpperCase() + v.slice(1)}
                </button>
              ))}
            </div>
          </div>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={profile.report_show_file_name}
            onChange={(e) => onChange("report_show_file_name", e.target.checked)}
          />
          <span>Include the original file name</span>
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={profile.report_show_analyst}
            onChange={(e) => onChange("report_show_analyst", e.target.checked)}
          />
          <span>Include my account email (&ldquo;checked by&rdquo;)</span>
        </label>
      </div>
    </section>
  );
}
