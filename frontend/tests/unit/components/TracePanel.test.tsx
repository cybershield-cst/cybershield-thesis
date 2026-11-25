import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import TracePanel, { describeChanges, isValidImageFile, normalize, TraceResult, viaText } from "@/components/TracePanel";
import { cleanErrorMessage } from "@/components/trace/TraceService";
import { found, foundAligned, foundDeep, foundLowConfidence, notFound, provenance } from "../../fixtures";
import { bodyOf, mockFetch } from "../../helpers";

const body = () => document.querySelector(".trace-body") as HTMLElement;

describe("isValidImageFile", () => {
  it("accepts supported formats including MPO and HEIC", () => {
    expect(isValidImageFile(new File(["x"], "photo.jpg", { type: "image/jpeg" }))).toBe(true);
    expect(isValidImageFile(new File(["x"], "photo.png", { type: "image/png" }))).toBe(true);
    expect(isValidImageFile(new File(["x"], "photo.webp", { type: "image/webp" }))).toBe(true);
    expect(isValidImageFile(new File(["x"], "photo.tiff", { type: "image/tiff" }))).toBe(true);
    expect(isValidImageFile(new File(["x"], "photo.bmp", { type: "image/bmp" }))).toBe(true);
    expect(isValidImageFile(new File(["x"], "photo.mpo", { type: "" }))).toBe(true);
    expect(isValidImageFile(new File(["x"], "photo.heic", { type: "image/heic" }))).toBe(true);
  });

  it("rejects unsupported formats such as GIF, SVG, and AVIF", () => {
    expect(isValidImageFile(new File(["x"], "anim.gif", { type: "image/gif" }))).toBe(false);
    expect(isValidImageFile(new File(["x"], "vector.svg", { type: "image/svg+xml" }))).toBe(false);
    expect(isValidImageFile(new File(["x"], "modern.avif", { type: "image/avif" }))).toBe(false);
    expect(isValidImageFile(new File(["x"], "script.js", { type: "text/javascript" }))).toBe(false);
  });
});

describe("cleanErrorMessage", () => {
  it("normalizes corrupted image errors separately", () => {
    const err = "Cannot trace file: Corrupted or invalid image: image file is truncated (45 bytes not processed)";
    expect(cleanErrorMessage(err)).toBe(
      "The uploaded image file is corrupted or invalid. Please check the file and try again."
    );
  });

  it("normalizes unsupported format errors", () => {
    const err = "Cannot trace file: Cannot identify image: unsupported format or not an image file";
    expect(cleanErrorMessage(err)).toBe(
      "The uploaded file is not a supported image format. Please upload a JPEG, PNG, WebP, TIFF, BMP, HEIC/HEIF, or MPO image."
    );
  });

  it("preserves unrelated error messages and provides fallback for undefined", () => {
    expect(cleanErrorMessage("Network timeout connecting to worker")).toBe(
      "Network timeout connecting to worker"
    );
    expect(cleanErrorMessage()).toBe("Forensic analysis failed");
  });
});

describe("describeChanges", () => {
  it("reports no change", () => {
    expect(describeChanges({ leak_scale: 1.01, rotation_deg: 0.2, mirrored: false, perspective: false, area_covered: 0.99 }))
      .toEqual(["no geometric change"]);
  });
  it("lists every alteration", () => {
    expect(describeChanges({ leak_scale: 0.68, rotation_deg: -12.5, mirrored: true, perspective: true, area_covered: 0.53 })).toEqual([
      "cropped to 53% of the image", "shrunk to 68%", "rotated 12.5°", "mirrored", "viewed at an angle (e.g. photo of a screen)",
    ]);
  });
  it("handles enlargement, integer rotation and null scale", () => {
    expect(describeChanges({ leak_scale: 1.5, rotation_deg: 90, mirrored: false, perspective: false, area_covered: 1 }))
      .toEqual(["enlarged to 150%", "rotated 90°"]);
    expect(describeChanges({ leak_scale: null, rotation_deg: 0, mirrored: false, perspective: false, area_covered: 1 }))
      .toEqual(["no geometric change"]);
  });
});

describe("viaText", () => {
  it("joins the chain", () => {
    expect(viaText({ via: ["a", "b"], leaked_mark_id: "", leaked_delivered_at: "" })).toBe("re-shared by a, then b");
  });
});

describe("normalize", () => {
  it("fills every missing section", () => {
    const n = normalize({});
    expect(n.found).toBe(false);
    expect(n.analysis.report_id).toBe("—");
    expect(n.file).toEqual({ format: "?", width: 0, height: 0, bytes: 0 });
    expect(n.registration).toEqual({ attempted: false });
    expect(n.exif.present).toBe(false);
    expect(n.xmp.ai_opt_out).toBe(false);
    expect(n.provenance).toBeNull();
    expect((n as { reason: string }).reason).toBe("");
  });
  it("fills missing provenance arrays and keeps given values", () => {
    const n = normalize({ found: false, reason: "r", provenance: { state: "Invalid" } as never, exif: { gps: true } as never });
    expect(n.provenance).toMatchObject({ state: "Invalid", history: [], issues: [], checks_passed: [], actions: [], training_mining: {}, ingredients: [] });
    expect(n.exif.gps).toBe(true);
    expect((n as { reason: string }).reason).toBe("r");
  });
});

describe("TraceResult", () => {
  it("shows a direct match and file summary", () => {
    render(<TraceResult result={found} raw={found} />);
    expect(within(body()).getByText("Match found")).toBeInTheDocument();
    expect(within(body()).getByText("Proof (visibly marked)")).toBeInTheDocument();
    expect(within(body()).getByText("Read directly")).toBeInTheDocument();
    expect(screen.getByText(/JPEG · 800×600 · 2.0 KB/)).toBeInTheDocument();
  });

  it("shows an aligned, re-shared match", () => {
    render(<TraceResult result={foundAligned} raw={foundAligned} />);
    const b = within(body());
    expect(b.getByText("Original")).toBeInTheDocument();
    expect(b.getByText("Aligned against your original first")).toBeInTheDocument();
    expect(b.getByText(/cropped to 50%/)).toBeInTheDocument();
    expect(b.getByText("b@x.com → c@y.com")).toBeInTheDocument();
    expect(b.getByText(/re-shared by b@x.com, then c@y.com/)).toBeInTheDocument();
    expect(b.getByText(/120 matching points/)).toBeInTheDocument();
  });

  it("shows a deep (tier 4) match with its high-confidence wording", () => {
    render(<TraceResult result={foundDeep} raw={foundDeep} />);
    const b = within(body());
    expect(b.getByText("AI-Resistant Deep Neural Match")).toBeInTheDocument();
    expect(b.getByText(/Watermark survived generative AI removal/)).toBeInTheDocument();
    expect(b.getByText("BCH_SUPER Valid (up to 8 bit flips corrected)")).toBeInTheDocument();
  });

  it("softens a low-confidence deep match and drops the high-confidence claims", () => {
    render(<TraceResult result={foundLowConfidence} raw={foundLowConfidence} />);
    const b = within(body());
    expect(b.getByText("Possible match (low confidence)")).toBeInTheDocument();
    expect(b.getByText(/may have been/)).toBeInTheDocument();
    expect(b.getByText(/legacy reference turned\) \(low confidence\)$/)).toBeInTheDocument();
    expect(b.getByText(/not proof on its own/)).toBeInTheDocument();
    expect(b.queryByText("AI-Resistant Deep Neural Match")).not.toBeInTheDocument();
    expect(b.queryByText(/Watermark survived generative AI removal/)).not.toBeInTheDocument();
    expect(b.queryByText(/BCH_SUPER Valid/)).not.toBeInTheDocument();
    expect(b.queryByText(/proving ownership/)).not.toBeInTheDocument();
    expect(document.querySelector(".trace-body .callout")).not.toHaveClass("alert");
  });

  it("shows no match with registration info and error", () => {
    const { rerender } = render(<TraceResult result={notFound} raw={null} />);
    expect(within(body()).getByText("No mark detected")).toBeInTheDocument();
    expect(within(body()).getByText(/7 of your delivered originals/)).toBeInTheDocument();
    rerender(<TraceResult result={{ ...notFound, registration: { attempted: true, error: true } }} raw={null} />);
    expect(within(body()).getByText(/failed with an error/)).toBeInTheDocument();
    rerender(<TraceResult result={{ ...notFound, registration: { attempted: false } }} raw={null} />);
    expect(within(body()).queryByText(/delivered originals/)).toBeNull();
  });

  it("switches sections and marks the active tab", async () => {
    render(<TraceResult result={found} raw={found} />);
    const nav = within(screen.getByRole("navigation", { name: "Trace results" }));

    await userEvent.click(nav.getByRole("button", { name: "C2PA" }));
    expect(nav.getByRole("button", { name: "C2PA" })).toHaveAttribute("aria-current", "true");
    const b = within(body());
    expect(b.getByText("Valid")).toHaveClass("ok-text");
    expect(b.getByText("Opened from original")).toBeInTheDocument();
    expect(b.getByText("custom.act")).toBeInTheDocument();
    expect(b.getByText("Earlier history")).toBeInTheDocument();
    expect(b.getByText("not allowed")).toBeInTheDocument();
    expect(b.getByText("2 integrity checks")).toBeInTheDocument();

    await userEvent.click(nav.getByRole("button", { name: "EXIF" }));
    expect(within(body()).getByText(/Contains GPS/)).toBeInTheDocument();
    expect(within(body()).getByText("Canon")).toBeInTheDocument();
    expect(within(body()).getByText("Other tags: Lens")).toBeInTheDocument();

    await userEvent.click(nav.getByRole("button", { name: "XMP rights" }));
    expect(within(body()).getByText("AI training reserved")).toBeInTheDocument();
  });

  it("shows empty sections", async () => {
    render(<TraceResult result={notFound} raw={null} />);
    const nav = within(screen.getByRole("navigation", { name: "Trace results" }));
    await userEvent.click(nav.getByRole("button", { name: "C2PA" }));
    expect(within(body()).getByText("No Content Credentials")).toBeInTheDocument();
    await userEvent.click(nav.getByRole("button", { name: "EXIF" }));
    expect(within(body()).getByText("No EXIF")).toBeInTheDocument();
    await userEvent.click(nav.getByRole("button", { name: "XMP rights" }));
    expect(within(body()).getByText("No XMP")).toBeInTheDocument();
  });

  it("describes C2PA issues and non-GPS EXIF / no opt-out XMP", async () => {
    const r = {
      ...found,
      provenance: { ...provenance, state: "Invalid", issues: ["signingCredential.untrusted"], history: [], training_mining: {}, actions: [] },
      exif: { ...found.exif, gps: false, other_tags: [] },
      xmp: { ...found.xmp, ai_opt_out: false },
    };
    const { rerender } = render(<TraceResult result={r} raw={r} />);
    const nav = within(screen.getByRole("navigation", { name: "Trace results" }));
    await userEvent.click(nav.getByRole("button", { name: "C2PA" }));
    expect(within(body()).getByText("Invalid")).toHaveClass("error");
    expect(within(body()).getByText(/development certificate/)).toBeInTheDocument();
    rerender(<TraceResult result={{ ...r, provenance: { ...r.provenance, issues: ["x", "y"] } }} raw={r} />);
    expect(within(body()).getByText("Problems: x, y")).toBeInTheDocument();
    await userEvent.click(nav.getByRole("button", { name: "EXIF" }));
    expect(within(body()).getByText("No GPS location data.")).toBeInTheDocument();
    await userEvent.click(nav.getByRole("button", { name: "XMP rights" }));
    expect(within(body()).getByText("No AI opt-out")).toBeInTheDocument();
  });

  it("prints reports with a descriptive title and restores it", async () => {
    document.title = "App";
    render(<TraceResult result={found} raw={found} />);
    await userEvent.click(screen.getByRole("button", { name: "Full forensic report" }));
    expect(window.print).toHaveBeenCalled();
    expect(document.title).toBe("forensic-report_leak_photo_2026-01-02");
    expect(document.querySelector(".trace-report h1")).toHaveTextContent("Leak traced to recipient");
    window.dispatchEvent(new Event("afterprint"));
    expect(document.title).toBe("App");
    await userEvent.click(screen.getByRole("button", { name: "Simple report" }));
    expect(document.title).toBe("trace-summary_leak_photo_2026-01-02");
  });

  it("exports the raw JSON, not the normalised copy", async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const blobs: Blob[] = [];
    vi.mocked(URL.createObjectURL).mockImplementation((b) => { blobs.push(b as Blob); return "blob:x"; });
    render(<TraceResult result={found} raw={{ raw: true }} />);
    await userEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(click).toHaveBeenCalled();
    expect(JSON.parse(await blobs[0].text())).toEqual({ raw: true });
  });

  it("renders extra actions", () => {
    render(<TraceResult result={found} raw={found} actions={<button>Extra</button>} />);
    expect(screen.getByRole("button", { name: "Extra" })).toBeInTheDocument();
  });
});

describe("TracePanel", () => {
  async function upload() {
    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    await userEvent.upload(input, new File(["x"], "leak.jpg", { type: "image/jpeg" }));
    fireEvent.submit(input.form!);
  }

  it("uploads the file, shows the result and saves it", async () => {
    vi.stubGlobal("prompt", vi.fn(() => "My title"));
    const f = mockFetch([
      { method: "POST", path: /^\/forensics\/trace/, body: found },
      { method: "POST", path: "/forensics/reports" },
    ]);
    render(<TracePanel onError={vi.fn()} />);
    await upload();
    expect(await screen.findByText("Match found", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(f.mock.calls[0][1]!.body).toBeInstanceOf(FormData);
    await userEvent.click(screen.getByRole("button", { name: "Save to My reports" }));
    expect(prompt).toHaveBeenCalledWith("Name this report (optional)", "leak photo.jpg");
    expect(bodyOf(f, "/forensics/reports")).toEqual({ report_id: "rep-1", title: "My title" });
    expect(await screen.findByRole("link", { name: /Saved/ })).toHaveAttribute("href", "/reports");
  });

  it("does not save when the prompt is cancelled", async () => {
    vi.stubGlobal("prompt", vi.fn(() => null));
    const f = mockFetch([{ method: "POST", path: /^\/forensics\/trace/, body: found }]);
    render(<TracePanel onError={vi.fn()} />);
    await upload();
    await userEvent.click(await screen.findByRole("button", { name: "Save to My reports" }));
    expect(f).toHaveBeenCalledTimes(1);
  });

  it("reports trace and save errors", async () => {
    const onError = vi.fn();
    mockFetch([{ method: "POST", path: /^\/forensics\/trace/, status: 400, body: { detail: "bad image" } }]);
    const { unmount } = render(<TracePanel onError={onError} />);
    await upload();
    await waitFor(() => expect(onError).toHaveBeenCalledWith(expect.objectContaining({ message: "bad image" })));
    unmount();

    vi.stubGlobal("prompt", vi.fn(() => ""));
    mockFetch([{ method: "POST", path: /^\/forensics\/trace/, body: found }, { method: "POST", path: "/forensics/reports", status: 500 }]);
    render(<TracePanel onError={onError} />);
    await upload();
    await userEvent.click(await screen.findByRole("button", { name: "Save to My reports" }));
    await waitFor(() => expect(onError).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("button", { name: "Save to My reports" })).toBeEnabled();
  });

  it("rejects non-image files before upload", async () => {
    const onError = vi.fn();
    const f = mockFetch([]);
    render(<TracePanel onError={onError} />);
    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File(["mock-file-content"], "mock-document.html", { type: "text/html" })] },
    });
    fireEvent.submit(input.form!);
    await waitFor(() => {
      expect(onError).toHaveBeenCalledWith(expect.objectContaining({
        message: "Please upload a valid image file (JPEG, PNG, WebP, TIFF, BMP, HEIC/HEIF, or MPO).",
      }));
    });
    expect(f).not.toHaveBeenCalled();
  });

  it("rejects unsupported image formats like GIF, SVG, and AVIF", async () => {
    const onError = vi.fn();
    const f = mockFetch([]);
    render(<TracePanel onError={onError} />);
    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File(["gif-bytes"], "animation.gif", { type: "image/gif" })] },
    });
    fireEvent.submit(input.form!);
    await waitFor(() => {
      expect(onError).toHaveBeenCalledWith(expect.objectContaining({
        message: "Please upload a valid image file (JPEG, PNG, WebP, TIFF, BMP, HEIC/HEIF, or MPO).",
      }));
    });
    expect(f).not.toHaveBeenCalled();
  });

  it("rejects images over the 50 MB trace limit before uploading", async () => {
    const onError = vi.fn();
    const f = mockFetch([]);
    render(<TracePanel onError={onError} />);
    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    const big = new File(["x"], "huge.jpg", { type: "image/jpeg" });
    Object.defineProperty(big, "size", { value: 50 * 1024 * 1024 + 1 });
    fireEvent.change(input, { target: { files: [big] } });
    fireEvent.submit(input.form!);
    await waitFor(() => {
      expect(onError).toHaveBeenCalledWith(expect.objectContaining({ message: expect.stringContaining("larger than 50 MB") }));
    });
    expect(f).not.toHaveBeenCalled();
  });

  it("clears prior results when a subsequent upload is rejected", async () => {
    const onError = vi.fn();
    mockFetch([{ method: "POST", path: /^\/forensics\/trace/, body: found }]);
    render(<TracePanel onError={onError} />);
    await upload();
    expect(await screen.findByText("Match found")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save to My reports" })).toBeInTheDocument();

    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File(["not an image"], "document.pdf", { type: "application/pdf" })] },
    });
    fireEvent.submit(input.form!);

    await waitFor(() => {
      expect(onError).toHaveBeenCalledWith(expect.objectContaining({
        message: "Please upload a valid image file (JPEG, PNG, WebP, TIFF, BMP, HEIC/HEIF, or MPO).",
      }));
    });
    expect(screen.queryByText("Match found")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save to My reports" })).not.toBeInTheDocument();
  });

  it("renders live queue position and transitions to completed trace", async () => {
    let pollCount = 0;
    const fn = vi.fn(async (url: string) => {
      if (url.includes("/forensics/trace")) {
        return new Response(JSON.stringify({ job_id: "async-job-1", status: "QUEUED" }), {
          status: 202,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/forensics/jobs/async-job-1")) {
        pollCount++;
        if (pollCount === 1) {
          return new Response(
            JSON.stringify({ status: "QUEUED", queue_position: 4, estimated_wait_s: 32 }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(
          JSON.stringify({ status: "COMPLETED", result: found }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fn);

    render(<TracePanel onError={vi.fn()} />);
    await upload();

    expect(await screen.findByText(/Waiting in queue \(Position #4\)/)).toBeInTheDocument();
    expect(screen.getByText("Queue #4")).toBeInTheDocument();

    expect(await screen.findByText("Match found", {}, { timeout: 3000 })).toBeInTheDocument();
  });
});
