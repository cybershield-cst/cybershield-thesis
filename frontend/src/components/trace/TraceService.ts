import { api } from "@/lib/api";
import type { Trace } from "./types";

const MAX_POLL_ATTEMPTS = 180;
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

async function pollForensicJob(jobId: string): Promise<Partial<Trace>> {
  for (let attempt = 0; attempt < MAX_POLL_ATTEMPTS; attempt++) {
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
    const status = await api<{ status: string; result?: Partial<Trace>; error?: string }>(
      `/forensics/jobs/${jobId}`
    );

    if (status.status === "COMPLETED" && status.result) {
      return status.result;
    }
    if (status.status === "FAILED") {
      throw new Error(status.error || "Forensic analysis failed");
    }
  }
  throw new Error("Forensic analysis timed out waiting for worker");
}

export async function uploadAndTraceFile(file: File): Promise<Partial<Trace>> {
  if (file.size > DIRECT_UPLOAD_THRESHOLD_BYTES) {
    const stagingKey = await uploadDirectToS3(file);
    const form = new FormData();
    form.append("staging_key", stagingKey);
    form.append("filename", file.name);

    const job = await api<{ job_id: string; status: string }>(
      "/forensics/trace?async_run=true",
      { method: "POST", body: form }
    );

    return pollForensicJob(job.job_id);
  }

  const body = new FormData();
  body.append("file", file);
  return api<Partial<Trace>>("/forensics/trace", { method: "POST", body });
}

