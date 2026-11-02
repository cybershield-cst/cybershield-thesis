"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import type { Folder } from "./types";

/** "Move" button that loads the folder list on first open and moves on selection. */
export function MoveMenu({
  currentParent,
  excludeId,
  onPick,
  onError,
}: {
  currentParent: string | null;
  excludeId?: string;
  onPick: (target: string) => void;
  onError: (e: unknown) => void;
}) {
  const [all, setAll] = useState<Folder[] | null>(null);

  if (all === null) {
    return (
      <button
        className="secondary small"
        onClick={() => api<Folder[]>("/folders/all").then(setAll).catch(onError)}
      >
        Move
      </button>
    );
  }

  // Show each folder with its full path; hide the item's own folder (and itself for folders)
  const byId = new Map(all.map((f) => [f.folder_id, f]));
  const label = (f: Folder): string =>
    (f.parent_id && byId.get(f.parent_id) ? `${label(byId.get(f.parent_id)!)} / ` : "") + f.name;
  const options = all
    .filter((f) => f.folder_id !== currentParent && f.folder_id !== excludeId)
    .map((f) => ({ id: f.folder_id, label: label(f) }))
    .sort((a, b) => a.label.localeCompare(b.label));

  return (
    <select
      className="move-select"
      autoFocus
      defaultValue=""
      onBlur={() => setAll(null)}
      onChange={(e) => {
        const v = e.target.value;
        setAll(null);
        if (v) onPick(v);
      }}
    >
      <option value="" disabled>
        Move to…
      </option>
      {currentParent !== null && <option value="root">My files (top level)</option>}
      {options.map((o) => (
        <option key={o.id} value={o.id}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

