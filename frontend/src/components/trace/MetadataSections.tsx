import React from "react";
import { Facts, type Exif, type Xmp } from "./types";

export function ExifSection({ e }: { e: Exif }) {
  if (!e.present) {
    return (
      <>
        <h3>No EXIF</h3>
        <p className="muted">The file carries no EXIF metadata.</p>
      </>
    );
  }

  return (
    <>
      <h3>EXIF</h3>
      <p className={e.gps ? "error" : "muted"} style={{ marginTop: 0 }}>
        {e.gps ? "⚠ Contains GPS location data." : "No GPS location data."}
      </p>
      <Facts rows={Object.entries(e.fields)} />
      {e.other_tags.length > 0 && (
        <p className="muted small-print">Other tags: {e.other_tags.join(", ")}</p>
      )}
    </>
  );
}

export function XmpSection({ x }: { x: Xmp }) {
  if (!x.present) {
    return (
      <>
        <h3>No XMP</h3>
        <p className="muted">No creator, rights or AI opt-out information is embedded.</p>
      </>
    );
  }

  return (
    <>
      <h3>XMP rights</h3>
      <p style={{ marginTop: 0 }}>
        {x.ai_opt_out ? (
          <span className="badge REVOKED">AI training reserved</span>
        ) : (
          <span className="badge EXPIRED">No AI opt-out</span>
        )}
      </p>
      <Facts rows={Object.entries(x.fields)} />
    </>
  );
}

