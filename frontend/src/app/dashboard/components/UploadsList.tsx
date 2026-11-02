"use client";

import type { Upload } from "./types";

export function UploadsList({
  uploads,
  onDismiss,
}: {
  uploads: Upload[];
  onDismiss: (id: string) => void;
}) {
  const activeUploads = uploads.filter((u) => u.state !== "done");
  if (activeUploads.length === 0) return null;

  return (
    <div className="card uploads">
      {activeUploads.map((u) => (
        <div key={u.id} className="upload-row">
          <span className="name">{u.name}</span>
          {u.state === "error" ? (
            <span className="error">{u.error}</span>
          ) : (
            <>
              <div className="bar">
                <div style={{ width: `${Math.round(u.progress * 100)}%` }} />
              </div>
              <span className="eyebrow" style={{ margin: 0 }}>
                {u.state === "processing" ? "Encrypting" : `${Math.round(u.progress * 100)}%`}
              </span>
            </>
          )}
          {u.state === "error" && (
            <button className="secondary small" onClick={() => onDismiss(u.id)}>
              Dismiss
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

