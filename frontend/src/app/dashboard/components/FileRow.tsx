"use client";

import { useState } from "react";
import SharePanel from "@/components/SharePanel";
import { API_URL, formatBytes } from "@/lib/api";
import { ConfirmRights } from "./ConfirmRights";
import { MoveMenu } from "./MoveMenu";
import { extension, type FileItem, fmtDate } from "./types";

function FileThumb({ file, ready }: { file: FileItem; ready: boolean }) {
  const content = `${API_URL}/transfers/${file.package_id}/content`;
  return (
    <a
      className="thumb"
      href={ready ? `${content}?inline=true` : undefined}
      target="_blank"
      rel="noreferrer"
    >
      {ready && file.is_image ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={`${API_URL}/transfers/${file.package_id}/preview`} alt="" loading="lazy" />
      ) : (
        <span className="ext">{extension(file.file_name)}</span>
      )}
    </a>
  );
}

function FileTags({ file, ready }: { file: FileItem; ready: boolean }) {
  return (
    <>
      {file.active_shares > 0 && <span className="shared-tag">Shared · {file.active_shares}</span>}
      {ready && !file.shareable && <span className="shared-tag not-shareable">Not shareable</span>}
      {ready && file.is_image && (
        <span className={`shared-tag ${file.watermark_enabled !== false ? "wm-tag-on" : "wm-tag-off"}`}>
          {file.watermark_enabled !== false ? "Watermarked" : "Original only"}
        </span>
      )}
    </>
  );
}

function WatermarkToggleButton({
  file,
  onToggle,
}: {
  file: FileItem;
  onToggle: () => void;
}) {
  const isOn = file.watermark_enabled !== false;
  return (
    <button
      type="button"
      className={`toggle-wm-btn ${isOn ? "active" : "inactive"}`}
      onClick={onToggle}
      title={
        isOn
          ? "Watermarking is ON: click to turn OFF (delivers original file unchanged)"
          : "Watermarking is OFF: click to turn ON"
      }
    >
      <span className="toggle-wm-dot" />
      <span className="toggle-wm-text">{isOn ? "WM: On" : "WM: Off"}</span>
    </button>
  );
}

function ShareButton({
  ready,
  shareable,
  sharing,
  confirming,
  onShare,
  onToggleConfirming,
}: {
  ready: boolean;
  shareable: boolean;
  sharing: boolean;
  confirming: boolean;
  onShare: () => void;
  onToggleConfirming: () => void;
}) {
  if (!ready) return null;
  if (shareable) {
    return (
      <button className="secondary small" onClick={onShare}>
        {sharing ? "Close" : "Share"}
      </button>
    );
  }
  return (
    <button className="small" onClick={onToggleConfirming}>
      {confirming ? "Close" : "Confirm rights"}
    </button>
  );
}

function FileRowActions(props: {
  file: FileItem;
  ready: boolean;
  sharing: boolean;
  confirming: boolean;
  folderId: string | null;
  content: string;
  onShare: () => void;
  onToggleWatermark: () => void;
  onToggleConfirming: () => void;
  onMove: (t: string) => void;
  onRename: () => void;
  onDelete: () => void;
  onError: (e: unknown) => void;
}) {
  const { file, ready } = props;
  return (
    <div className="row-actions">
      {ready && file.is_image && (
        <WatermarkToggleButton file={file} onToggle={props.onToggleWatermark} />
      )}
      {ready && (
        <a className="button secondary small" href={props.content}>
          Download
        </a>
      )}
      <ShareButton
        ready={ready}
        shareable={file.shareable}
        sharing={props.sharing}
        confirming={props.confirming}
        onShare={props.onShare}
        onToggleConfirming={props.onToggleConfirming}
      />
      <MoveMenu
        currentParent={props.folderId}
        onPick={props.onMove}
        onError={props.onError}
      />
      <button className="secondary small" onClick={props.onRename}>
        Rename
      </button>
      <button className="danger small" onClick={props.onDelete}>
        Delete
      </button>
    </div>
  );
}

export function FileRow(props: {
  file: FileItem;
  folderId: string | null;
  sharing: boolean;
  onShare: () => void;
  onToggleWatermark: () => void;
  onRename: () => void;
  onDelete: () => void;
  onMove: (target: string) => void;
  onChanged: () => void;
  onError: (e: unknown) => void;
}) {
  const f = props.file;
  const ready = f.status === "READY";
  const [confirming, setConfirming] = useState(false);
  const content = `${API_URL}/transfers/${f.package_id}/content`;

  return (
    <li className={`file-row ${props.sharing ? "open" : ""}`}>
      <FileThumb file={f} ready={ready} />
      <span className="file-name">
        <span className="name-text" title={f.file_name}>
          {f.file_name}
        </span>
        <FileTags file={f} ready={ready} />
      </span>
      <span className="meta muted">
        {ready ? (
          `${formatBytes(f.file_size_bytes)} · ${fmtDate(f.created_at)}`
        ) : (
          <span className={`badge ${f.status}`}>{f.status}</span>
        )}
      </span>
      <FileRowActions
        file={f}
        ready={ready}
        sharing={props.sharing}
        confirming={confirming}
        folderId={props.folderId}
        content={content}
        onShare={props.onShare}
        onToggleWatermark={props.onToggleWatermark}
        onToggleConfirming={() => setConfirming(!confirming)}
        onMove={props.onMove}
        onRename={props.onRename}
        onDelete={props.onDelete}
        onError={props.onError}
      />
      {props.sharing && f.shareable && (
        <div className="share-drawer">
          <SharePanel
            target={{
              kind: "file",
              id: f.package_id,
              isImage: f.is_image,
              watermarkEnabled: f.watermark_enabled !== false,
            }}
            onChanged={props.onChanged}
            onError={props.onError}
          />
        </div>
      )}
      {confirming && !f.shareable && (
        <div className="share-drawer">
          <ConfirmRights
            packageId={f.package_id}
            onDone={() => {
              setConfirming(false);
              props.onChanged();
            }}
            onError={props.onError}
          />
        </div>
      )}
    </li>
  );
}
