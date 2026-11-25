"use client";

import SharePanel from "@/components/SharePanel";
import { FolderIcon } from "./FolderIcon";
import { MoveMenu } from "./MoveMenu";
import type { Folder } from "./types";

export function FolderRow({
  folder,
  folderId,
  sharing,
  onOpen,
  onToggleShare,
  onMove,
  onRename,
  onDelete,
  onChanged,
  onError,
}: {
  folder: Folder;
  folderId: string | null;
  sharing: boolean;
  onOpen: (id: string | null) => void;
  onToggleShare: () => void;
  onMove: (t: string) => void;
  onRename: () => void;
  onDelete: () => void;
  onChanged: () => void;
  onError: (e: unknown) => void;
}) {
  return (
    <li className="file-row">
      <button
        className="thumb folder"
        onClick={() => onOpen(folder.folder_id)}
        aria-label={`Open ${folder.name}`}
      >
        <FolderIcon />
      </button>
      <button
        className="file-name link-like"
        onClick={() => onOpen(folder.folder_id)}
      >
        {folder.name}
      </button>
      <span className="meta muted">Folder</span>
      <div className="row-actions">
        <button className="secondary small" onClick={onToggleShare} aria-expanded={sharing}>
          Share gallery
        </button>
        <MoveMenu
          currentParent={folderId}
          excludeId={folder.folder_id}
          onPick={onMove}
          onError={onError}
        />
        <button className="secondary small" onClick={onRename}>
          Rename
        </button>
        <button className="danger small" onClick={onDelete}>
          Delete
        </button>
      </div>
      {sharing && (
        <div className="share-drawer">
          <SharePanel
            target={{ kind: "folder", id: folder.folder_id, name: folder.name }}
            title={folder.name}
            onClose={onToggleShare}
            onChanged={onChanged}
            onError={onError}
          />
        </div>
      )}
    </li>
  );
}
