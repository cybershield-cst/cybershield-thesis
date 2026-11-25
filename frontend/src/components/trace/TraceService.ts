import { api } from "@/lib/api";
import type { ForensicsQueueStatus, Trace } from "./types";

const MAX_POLL_ATTEMPTS = 600;
const POLL_INTERVAL_MS = 1000;
const DIRECT_UPLOAD_THRESHOLD_BYTES = 5 * 1024 * 1024;

async function uploadDirectToS3(file: File): Promise<string> {
  const { staging_key, upload_url } = await api<{ staging_key: string; upload_url: string }>(
    "/forensics/upload-url",
    { method: "POST" }
  );

  const putRes = await fetch(upload_url, {
    method: "PUT",
    body: file,
    headers: { "Content-Type": file.type || "image/jpeg" },
  });

  if (!putRes.ok) {
    throw new Error(`S3 direct upload failed (${putRes.status})`);
  }

  return staging_key;
}

type JobPollResponse = {
  status: string;
  result?: Partial<Trace>;
  error?: string;
  queue_position?: number | null;
  estimated_wait_s?: number | null;
};

const UNSUPPORTED_PATTERNS = ["cannot identify image", "unsupportedimage", "unsupported format"];

function isCorruptedImageError(msg: string): boolean {
  return msg.toLowerCase().includes("corrupted or invalid image");
}

function isUnsupportedImageError(msg: string): boolean {
  const lower = msg.toLowerCase();
  return UNSUPPORTED_PATTERNS.some((pattern) => lower.includes(pattern));
}

/**
 * Normalizes backend decoder and worker errors into user-friendly messages.
 *
 * @param rawError - The raw error string returned from the backend/worker.
 * @returns A user-friendly error message.
 */
export function cleanErrorMessage(rawError?: string): string {
  if (!rawError) return "Forensic analysis failed";
  if (isCorruptedImageError(rawError)) {
    return "The uploaded image file is corrupted or invalid. Please check the file and try again.";
  }
  if (isUnsupportedImageError(rawError)) {
    return "The uploaded file is not a supported image format. Please upload a JPEG, PNG, WebP, TIFF, BMP, HEIC/HEIF, or MPO image.";
  }
  return rawError;
}

function handlePollStatus(res: JobPollResponse): Partial<Trace> | null {
  if (res.status === "COMPLETED" && res.result) {
    return res.result;
  }
  if (res.status === "FAILED") {
    throw new Error(cleanErrorMessage(res.error));
  }
  return null;
}

export async function pollForensicJob(
  jobId: string,
  onProgress?: (status: ForensicsQueueStatus) => void,
): Promise<Partial<Trace>> {
  for (let attempt = 0; attempt < MAX_POLL_ATTEMPTS; attempt++) {
    if (attempt > 0) {
      await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
    }
    const res = await api<JobPollResponse>(`/forensics/jobs/${jobId}`);
    onProgress?.({
      queue_position: res.queue_position,
      estimated_wait_s: res.estimated_wait_s,
      status: res.status,
    });

    const result = handlePollStatus(res);
    if (result) return result;
  }
  throw new Error("Forensic analysis timed out waiting for worker");
}

export async function uploadAndTraceFile(
  file: File,
  onProgress?: (status: ForensicsQueueStatus) => void,
): Promise<Partial<Trace>> {
  if (file.size > DIRECT_UPLOAD_THRESHOLD_BYTES) {
    const stagingKey = await uploadDirectToS3(file);
    const form = new FormData();
    form.append("staging_key", stagingKey);
    form.append("filename", file.name);

    const job = await api<{ job_id?: string; status?: string } | Partial<Trace>>(
      "/forensics/trace?async_run=true",
      { method: "POST", body: form }
    );

    if ("job_id" in job && job.job_id) {
      return pollForensicJob(job.job_id, onProgress);
    }
    return job as Partial<Trace>;
  }

  const body = new FormData();
  body.append("file", file);
  const res = await api<{ job_id?: string; status?: string } | Partial<Trace>>(
    "/forensics/trace?async_run=true",
    { method: "POST", body }
  );

  if ("job_id" in res && res.job_id) {
    return pollForensicJob(res.job_id, onProgress);
  }
  return res as Partial<Trace>;
}
