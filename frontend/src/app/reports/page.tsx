"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { PageHead } from "@/components/Brand";
import { normalize, TraceResult, type Trace } from "@/components/TracePanel";
import { DEFAULT_PRIVACY, type ReportPrivacy } from "@/components/TraceReport";
import { api, ApiError } from "@/lib/api";
import { askConfirm } from "@/lib/dialog";
import { loginPath } from "@/lib/next";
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

// Reports saved before migration 010 hold the worker's placeholder instead of NULL
const VAULT_PLACEHOLDER = /^None \(unwatermarked vault original\)$/;

/** A visual match to an unwatermarked vault original: found, but no recipient to trace. */
function isVaultMatch(r: Saved): boolean {
  return r.found && (!r.recipient_email || VAULT_PLACEHOLDER.test(r.recipient_email));
}

function ResultBadge({ report }: { report: Saved }) {
  if (!report.found) return <span className="badge expired">No match</span>;
  if (isVaultMatch(report)) return <span className="badge info">Vault match</span>;
  return <span className="badge failed">Match</span>;
}

const fmtDate = (s: string) => new Date(s).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

type OpenReport = { info: Saved; result: Trace; raw: unknown };

const reportLabel = (r: Saved) => r.title ?? r.file_name ?? "Untitled report";

function useSessionGuard(setError: (m: string | null) => void) {
  const router = useRouter();
  // Any 401 means the session ended: sign in again
  return useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) router.push(loginPath());
      else setError((err as Error).message);
    },
    [router, setError],
  );
}

function usePrivacy() {
  const [privacy, setPrivacy] = useState<ReportPrivacy>(DEFAULT_PRIVACY);
  useEffect(() => {
    api<ReportPrivacy>("/auth/profile")
      .then((p) => setPrivacy({ ...DEFAULT_PRIVACY, ...p }))
      .catch(() => {});
  }, []);
  return privacy;
}

function useSavedReports() {
  const [reports, setReports] = useState<Saved[] | null>(null);
  const [open, setOpen] = useState<OpenReport | null>(null);
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const guard = useSessionGuard(setError);

  const load = useCallback(() => api<Saved[]>("/forensics/reports").then(setReports).catch(guard), [guard]);
  useEffect(() => { load(); }, [load]);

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
    const message = `Delete the report "${r.title ?? r.file_name ?? "untitled"}"? It's permanently destroyed.`;
    if (!(await askConfirm(message, { confirmLabel: "Delete", danger: true }))) return;
    try {
      await api(`/forensics/reports/${r.report_id}`, { method: "DELETE" });
      setOpen((o) => (o?.info.report_id === r.report_id ? null : o));
      load();
    } catch (err) {
      guard(err);
    }
  }

  return { reports, open, close: () => setOpen(null), loadingId, error, view, remove };
}

export default function ReportsPage() {
  const { reports, open, close, loadingId, error, view, remove } = useSavedReports();
  const privacy = usePrivacy();

  if (open) {
    return <OpenReportView open={open} privacy={privacy} error={error} onBack={close} onRemove={remove} />;
  }

  return (
    <main className="main">
      <div className="main-inner">
        <PageHead
          eyebrow="Leak tracing"
          title="My reports"
          lead="Trace results you chose to save. Each is stored encrypted and can be opened only while you're signed in."
          actions={<Link href="/trace" className="btn small">New trace</Link>}
        />
        {error && <p className="error">{error}</p>}
        <ReportsList reports={reports} loadingId={loadingId} onView={view} onRemove={remove} />
      </div>
    </main>
  );
}

function ReportsList({
  reports,
  loadingId,
  onView,
  onRemove,
}: {
  reports: Saved[] | null;
  loadingId: string | null;
  onView: (r: Saved) => void;
  onRemove: (r: Saved) => void;
}) {
  if (reports === null) {
    return (
      <>
        <div role="status" className="sr-only">Loading reports…</div>
        <ReportsCardSkeleton />
      </>
    );
  }
  return (
    <section className="card">
      {reports.length === 0 ? (
        <div className="empty">
          <p><b>No saved reports yet</b></p>
          <p className="muted">Run a trace, then choose <b>Save to My reports</b>. <Link href="/trace">Trace an image →</Link></p>
        </div>
      ) : (
        <ReportTable reports={reports} loadingId={loadingId} onView={onView} onRemove={onRemove} />
      )}
    </section>
  );
}

function OpenReportView({
  open,
  privacy,
  error,
  onBack,
  onRemove,
}: {
  open: OpenReport;
  privacy: ReportPrivacy;
  error: string | null;
  onBack: () => void;
  onRemove: (r: Saved) => void;
}) {
  const i = open.info;
  return (
    <main className="main">
      <div className="main-inner">
        <div>
          <button type="button" className="crumb" onClick={onBack}>← All reports</button>
        </div>
        <PageHead
          eyebrow={`Saved report · ${fmtDate(i.saved_at)}`}
          title={reportLabel(i)}
          lead={`Traced ${fmtDate(i.analysed_at)}. Stored encrypted; only you can open it.`}
        />
        {error && <p className="error">{error}</p>}
        <TraceResult
          result={open.result}
          raw={open.raw}
          privacy={privacy}
          actions={
            <button type="button" className="btn danger small" onClick={() => onRemove(i)}>
              Delete report
            </button>
          }
        />
      </div>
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
      <table className="table wide">
        <thead>
          <tr><th>Report</th><th>Result</th><th>Recipient</th><th>Traced</th><th /></tr>
        </thead>
        <tbody>
          {reports.map((r) => (
            <ReportRow key={r.report_id} report={r} opening={loadingId === r.report_id} onView={onView} onRemove={onRemove} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RecipientCell({ report }: { report: Saved }) {
  if (isVaultMatch(report)) return <span className="muted">Vault original</span>;
  return <>{report.recipient_email ?? <span className="muted">—</span>}</>;
}

function ReportRow({
  report: r,
  opening,
  onView,
  onRemove,
}: {
  report: Saved;
  opening: boolean;
  onView: (r: Saved) => void;
  onRemove: (r: Saved) => void;
}) {
  const showFileName = Boolean(r.title && r.file_name && r.title !== r.file_name);
  return (
    <tr>
      <td className="name">
        <button type="button" className="file-name link-like" onClick={() => onView(r)} title={r.file_name ?? ""}>
          {reportLabel(r)}
        </button>
        {showFileName && <div className="small muted">{r.file_name}</div>}
      </td>
      <td data-label="Result">
        <ResultBadge report={r} />
      </td>
      <td data-label="Recipient" className="span">
        <RecipientCell report={r} />
      </td>
      <td data-label="Traced" className="mono">{fmtDate(r.analysed_at)}</td>
      <td className="num">
        <div className="row">
          <button type="button" className="btn secondary small" onClick={() => onView(r)} disabled={opening}>
            {opening ? "Opening…" : "Open"}
          </button>
          <button type="button" className="btn danger small" onClick={() => onRemove(r)}>
            Delete
          </button>
        </div>
      </td>
    </tr>
  );
}
