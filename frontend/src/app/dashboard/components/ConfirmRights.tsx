"use client";

import Link from "next/link";
import { useState } from "react";
import { post } from "@/lib/api";

/** Confirm rights for a file uploaded without confirmation; makes it shareable. */
export function ConfirmRights({
  packageId,
  onDone,
  onError,
}: {
  packageId: string;
  onDone: () => void;
  onError: (e: unknown) => void;
}) {
  const [rights, setRights] = useState(false);
  const [terms, setTerms] = useState(false);
  const [busy, setBusy] = useState(false);

  async function confirm() {
    setBusy(true);
    try {
      await post(`/transfers/${packageId}/confirm-rights`, {
        rights_confirmed: rights,
        accept_terms: terms,
      });
      onDone();
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack" style={{ gap: 10, padding: "6px 0" }}>
      <p className="muted small-print" style={{ margin: 0 }}>
        This file can&apos;t be shared until you confirm your rights to it.
      </p>
      <label className="check-row">
        <input type="checkbox" checked={rights} onChange={(e) => setRights(e.target.checked)} />
        I own this image, or hold a licence to distribute it
      </label>
      <label className="check-row">
        <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} />
        <span>
          I agree to the{" "}
          <Link href="/terms" target="_blank" rel="noopener noreferrer" style={{ textDecoration: "underline", color: "inherit" }}>
            terms of use
          </Link>
        </span>
      </label>
      <button
        className="small"
        style={{ alignSelf: "flex-start" }}
        disabled={!rights || !terms || busy}
        onClick={confirm}
      >
        {busy ? "Confirming…" : "Confirm and make shareable"}
      </button>
    </div>
  );
}

