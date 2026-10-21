"use client";

import { useState } from "react";
import { saveBlob } from "@/lib/api";

/** One-time display of the recovery key and recovery codes, with copy and download.
 *  The server keeps only hashes of the codes and never stores the key, so this is the
 *  only time they can be seen. */
export default function RecoveryCodes({ codes, recoveryKey, email }: { codes: string[]; recoveryKey?: string; email?: string }) {
  const [copied, setCopied] = useState(false);
  const text =
    `CyberShield account recovery${email ? ` for ${email}` : ""}\n` +
    `Generated ${new Date().toISOString().slice(0, 10)}. Keep this somewhere safe, like a password manager.\n\n` +
    (recoveryKey
      ? `RECOVERY KEY (resets a forgotten password without losing your files):\n${recoveryKey}\n\n`
      : "") +
    "RECOVERY CODES (each works once, in place of your authenticator code):\n" +
    codes.join("\n") + "\n";

  async function copy() {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="stack" style={{ width: "100%" }}>
      {recoveryKey && (
        <div className="stack" style={{ gap: 6 }}>
          <span className="eyebrow" style={{ margin: 0 }}>Recovery key: for a forgotten password</span>
          <code className="recovery-key">{recoveryKey}</code>
        </div>
      )}
      <span className="eyebrow" style={{ margin: 0 }}>Recovery codes: for a lost phone</span>
      <ol className="recovery-codes">
        {codes.map((c) => <li key={c}><code>{c}</code></li>)}
      </ol>
      <div className="row">
        <button type="button" className="secondary" onClick={copy}>{copied ? "Copied" : "Copy"}</button>
        <button type="button" className="secondary"
          onClick={() => saveBlob(new Blob([text], { type: "text/plain" }), "cybershield-recovery.txt")}>
          Download .txt
        </button>
      </div>
    </div>
  );
}
