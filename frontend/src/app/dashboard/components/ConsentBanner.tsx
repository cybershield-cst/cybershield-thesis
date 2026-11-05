"use client";

import Link from "next/link";

export function ConsentBanner({
  rightsOk,
  termsOk,
  onRightsChange,
  onTermsChange,
}: {
  rightsOk: boolean;
  termsOk: boolean;
  onRightsChange: (checked: boolean) => void;
  onTermsChange: (checked: boolean) => void;
}) {
  const isOk = rightsOk && termsOk;
  return (
    <div className={`consent ${isOk ? "ok" : ""}`}>
      <label className="check-row">
        <input
          type="checkbox"
          checked={rightsOk}
          onChange={(e) => onRightsChange(e.target.checked)}
        />
        I own the images I upload, or hold a licence to distribute them
      </label>
      <label className="check-row">
        <input
          type="checkbox"
          checked={termsOk}
          onChange={(e) => onTermsChange(e.target.checked)}
        />
        <span>
          I agree to the{" "}
          <Link href="/terms" target="_blank" rel="noopener noreferrer" style={{ textDecoration: "underline", color: "inherit" }}>
            terms of use
          </Link>
        </span>
      </label>
      {!isOk && (
        <span className="muted small-print">
          Without both, uploads are stored but can&apos;t be shared (no watermarked delivery). You can confirm later per file.
        </span>
      )}
    </div>
  );
}

