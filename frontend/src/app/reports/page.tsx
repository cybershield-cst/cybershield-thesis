"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { normalize, TraceResult, type Trace } from "@/components/TracePanel";
import { DEFAULT_PRIVACY, type ReportPrivacy } from "@/components/TraceReport";
import { api, ApiError } from "@/lib/api";
import { ReportsCardSkeleton } from "@/components/skeleton/Skeleton";

type Saved = {
  report_id: string;
  title: string | null;
  file_name: string | null;
  sha256: string;
  found: boolean;
  recipient_email: string | null;
  analysed_at: string;
  saved_at: string;
};

const fmtDate = (s: string) => new Date(s).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export default function ReportsPage() {
  const router = useRouter();
  const [reports, setReports] = useState<Saved[] | null>(null);
  const [open, setOpen] = useState<{ info: Saved; result: Trace; raw: unknown } | null>(null);
  const [privacy, setPrivacy] = useState<ReportPrivacy>(DEFAULT_PRIVACY);
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Any 401 means the session ended: sign in again
  const guard = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) router.push("/login");
      else setError((err as Error).message);
    },
    [router],
  );

  const load = useCallback(() => api<Saved[]>("/forensics/reports").then(setReports).catch(guard), [guard]);

  useEffect(() => {
    load();
    api<ReportPrivacy>("/auth/profile")
      .then((p) => setPrivacy({ ...DEFAULT_PRIVACY, ...p }))
      .catch(() => {});
  }, [load]);

  async function view(r: Saved) {
    setLoadingId(r.report_id);
    setError(null);
    try {
      // Decrypted server-side with your signed-in key; stored encrypted in the vault
      const full = await api<Saved & { result: Partial<Trace> }>(`/forensics/reports/${r.report_id}`);
      setOpen({ info: r, result: normalize(full.result), raw: full.result });
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      guard(err);
    } finally {
      setLoadingId(null);
    }
  }

  async function remove(r: Saved) {
    if (!confirm(`Delete the report "${r.title ?? r.file_name ?? "untitled"}"? It's permanently destroyed.`)) return;
    try {
      await api(`/forensics/reports/${r.report_id}`, { method: "DELETE" });
      if (open?.info.report_id === r.report_id) setOpen(null);
      load();
    } catch (err) {
      guard(err);
    }
  }

  if (open) {
    return <OpenReportView open={open} privacy={privacy} error={error} onBack={() => setOpen(null)} onRemove={remove} />;
  }

  return (
    <main className="wide">
      <span className="eyebrow">Leak tracing</span>
      <h1>My reports</h1>
      <p className="muted lead-narrow">
        Trace results you chose to save. Each is stored encrypted and can be opened only while you&apos;re signed in.
      </p>
      {error && <p className="error">{error}</p>}

      {reports === null ? (
        <>
          <div role="status" className="sr-only">Loading reports…</div>
          <ReportsCardSkeleton />
        </>
      ) : (
        <section className="card">
          {reports.length === 0 ? (
            <div className="empty">
              <p><b>No saved reports yet</b></p>
              <p className="muted">Run a trace, then choose <b>Save to My reports</b>. <Link href="/trace">Trace an image →</Link></p>
            </div>
          ) : (
            <ReportTable reports={reports} loadingId={loadingId} onView={view} onRemove={remove} />
          )}
        </section>
      )}
    </main>
  );
}

function OpenReportView({
  open,
  privacy,
  error,
  onBack,
  onRemove,
}: {
  open: { info: Saved; result: Trace; raw: unknown };
  privacy: ReportPrivacy;
  error: string | null;
  onBack: () => void;
  onRemove: (r: Saved) => void;
}) {
  const i = open.info;
  return (
    <main className="wide">
      <button className="crumb" onClick={onBack}>← All reports</button>
      <span className="eyebrow" style={{ display: "block", marginTop: 12 }}>Saved report · {fmtDate(i.saved_at)}</span>
      <h1>{i.title ?? i.file_name ?? "Untitled report"}</h1>
      <p className="muted lead-narrow">
        Traced {fmtDate(i.analysed_at)}. Stored encrypted; only you can open it.
      </p>
      {error && <p className="error">{error}</p>}
      <TraceResult
        result={open.result}
        raw={open.raw}
        privacy={privacy}
        actions={<button className="danger small" onClick={() => onRemove(i)}>Delete report</button>}
      />
    </main>
  );
}

function ReportTable({
  reports,
  loadingId,
  onView,
  onRemove,
}: {
  reports: Saved[];
  loadingId: string | null;
  onView: (r: Saved) => void;
  onRemove: (r: Saved) => void;
}) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr><th>Report</th><th>Result</th><th>Recipient</th><th>Traced</th><th /></tr>
        </thead>
        <tbody>
          {reports.map((r) => (
            <tr key={r.report_id}>
              <td>
                <button className="file-name link-like" onClick={() => onView(r)} title={r.file_name ?? ""}>
                  {r.title ?? r.file_name ?? "Untitled report"}
                </button>
                {r.title && r.file_name && r.title !== r.file_name && <div className="muted" style={{ fontSize: 12 }}>{r.file_name}</div>}
              </td>
              <td><span className={`badge ${r.found ? "REVOKED" : "EXPIRED"}`}>{r.found ? "Match" : "No match"}</span></td>
              <td>{r.recipient_email ?? <span className="muted">—</span>}</td>
              <td>{fmtDate(r.analysed_at)}</td>
              <td style={{ textAlign: "right" }}>
                <div className="row" style={{ justifyContent: "flex-end" }}>
                  <button className="secondary small" onClick={() => onView(r)} disabled={loadingId === r.report_id}>
                    {loadingId === r.report_id ? "Opening…" : "Open"}
                  </button>
                  <button className="danger small" onClick={() => onRemove(r)}>Delete</button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
