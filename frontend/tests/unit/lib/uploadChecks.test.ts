import { expect, it } from "vitest";
import { MAX_UPLOAD_BYTES, refuseUpload } from "@/app/dashboard/components/useUploadManager";

const sized = (name: string, size: number) => Object.defineProperty(new File(["x"], name), "size", { value: size });

it("refuses empty, oversized and long-named files before calling the API", () => {
  expect(refuseUpload(sized("a.jpg", 0))).toBe("This file is empty.");
  expect(refuseUpload(sized("a.jpg", MAX_UPLOAD_BYTES + 1))).toMatch(/up to 100\.0 MB; this one is 100\.0 MB/);
  expect(refuseUpload(sized(`${"n".repeat(256)}.jpg`, 10))).toMatch(/name is too long/);
  expect(refuseUpload(sized("a.jpg", MAX_UPLOAD_BYTES))).toBeNull();
});
