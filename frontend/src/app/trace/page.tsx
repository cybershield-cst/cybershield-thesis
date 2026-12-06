"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { PageHead } from "@/components/Brand";
import TracePanel from "@/components/TracePanel";
import { TraceSkeleton } from "@/components/skeleton/Skeleton";
import { DEFAULT_PRIVACY, type ReportPrivacy } from "@/components/TraceReport";
import { api, ApiError } from "@/lib/api";
import { loginPath } from "@/lib/next";

export default function TracePage() {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [privacy, setPrivacy] = useState<ReportPrivacy>(DEFAULT_PRIVACY);
  const [error, setError] = useState<string | null>(null);

  // Any 401 means the session ended: sign in again
  const guard = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) router.push(loginPath());
      else setError((err as Error).message);
    },
    [router],
  );

  useEffect(() => {
    // The profile holds the shareable-report privacy choices; loading it also checks the session
    api<ReportPrivacy>("/auth/profile")
      .then((p) => {
        setPrivacy({
          report_recipient: p.report_recipient ?? DEFAULT_PRIVACY.report_recipient,
          report_show_file_name: p.report_show_file_name ?? DEFAULT_PRIVACY.report_show_file_name,
          report_show_analyst: p.report_show_analyst ?? DEFAULT_PRIVACY.report_show_analyst,
        });
        setReady(true);
      })
      .catch(guard);
  }, [guard]);

  if (!ready) {
    return error ? (
      <main className="main">
        <div className="main-inner">
          <p className="error">{error}</p>
        </div>
      </main>
    ) : (
      <TraceSkeleton />
    );
  }

  return (
    <main className="main">
      <div className="main-inner">
        <PageHead
          eyebrow="Leak tracing"
          title="Trace a leaked image"
          lead="Every copy you share carries an invisible mark unique to its recipient. Upload a copy you found online and we'll tell you whose it was, even if it was re-saved, compressed, resized, cropped, rotated or screenshotted."
        />
        {error && <p className="error">{error}</p>}
        <TracePanel onError={guard} privacy={privacy} />
        <p className="small muted">
          The image is held in temporary storage only during analysis, then deleted. Altered copies are matched against your originals, which can take up to a minute. Very small crops or heavy edits may not be traceable.
        </p>
      </div>
    </main>
  );
}
