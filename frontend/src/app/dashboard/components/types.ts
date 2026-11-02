export type FileItem = {
  package_id: string;
  file_name: string;
  file_size_bytes: number;
  status: "PROCESSING" | "READY" | "FAILED" | "EXPIRED";
  created_at: string;
  active_shares: number;
  folder_id: string | null;
  is_image: boolean;
  watermark_enabled: boolean;
  shareable: boolean; // owner confirmed rights + accepted the Terms
};

export type Folder = { folder_id: string; name: string; parent_id: string | null };

export type Upload = {
  id: string;
  name: string;
  progress: number;
  state: "uploading" | "processing" | "done" | "error";
  error?: string;
};

export const fmtDate = (s: string) =>
  new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

export function extension(name: string) {
  const m = name.match(/\.([a-z0-9]{1,5})$/i);
  return m ? m[1].toUpperCase() : "FILE";
}

