import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import TraceReport, { DEFAULT_PRIVACY } from "@/components/TraceReport";
import { found, foundAligned, foundDeep, foundLowConfidence, notFound, provenance } from "../../fixtures";

const text = () => document.querySelector(".trace-report")!.textContent!;

describe("TraceReport", () => {
  it("is print-only and hidden from assistive tech", () => {
    render(<TraceReport r={found} variant="simple" />);
    expect(document.querySelector(".trace-report")).toHaveClass("print-only");
    expect(document.querySelector(".trace-report")).toHaveAttribute("aria-hidden", "true");
  });

  describe.each(["simple", "full"] as const)("%s report verdict", (variant) => {
    const heading = () => screen.getByRole("heading", { level: 1, hidden: true });
    const verdict = () => document.querySelector(".report-verdict")!;

    it("hedges the heading and verdict of a low-confidence match", () => {
      render(<TraceReport r={foundLowConfidence} variant={variant} privacy={{ ...DEFAULT_PRIVACY, report_recipient: "full" }} />);
      expect(heading()).toHaveTextContent("Possible leak source (low confidence)");
      expect(verdict()).toHaveClass("warn");
      expect(verdict()).not.toHaveClass("hit");
      expect(verdict().textContent).toContain("This file may be a copy delivered to client@example.com");
      expect(verdict().textContent).toContain("(low confidence: confirm another way)");
      expect(text()).not.toContain("Leak traced to recipient");
      expect(text()).not.toContain("This file is a copy");
    });

    it.each([["direct", found], ["deep", foundDeep]])("keeps the definitive wording for a %s match", (_, r) => {
      render(<TraceReport r={r} variant={variant} privacy={{ ...DEFAULT_PRIVACY, report_recipient: "full" }} />);
      expect(heading()).toHaveTextContent("Leak traced to recipient");
      expect(verdict()).toHaveClass("hit");
      expect(verdict().textContent).toContain("This file is a copy delivered to client@example.com");
      expect(verdict().textContent).not.toContain("low confidence");
    });
  });

  describe("simple", () => {
    it("masks the recipient by default", () => {
      render(<TraceReport r={found} variant="simple" />);
      expect(DEFAULT_PRIVACY.report_recipient).toBe("masked");
      expect(text()).toContain("c***@example.com");
      expect(text()).not.toContain("client@example.com");
      expect(text()).toContain("of “orig.jpg”");
      expect(text()).not.toContain("owner@x.com");
    });

    it("shows the full recipient and analyst when allowed", () => {
      render(<TraceReport r={found} variant="simple" privacy={{ report_recipient: "full", report_show_file_name: true, report_show_analyst: true }} />);
      expect(text()).toContain("client@example.com");
      expect(text()).toContain("owner@x.com");
    });

    it("hides the recipient and file names", () => {
      render(<TraceReport r={found} variant="simple" privacy={{ report_recipient: "hidden", report_show_file_name: false, report_show_analyst: false }} />);
      expect(text()).toContain("to a specific recipient");
      expect(text()).toContain("Identified; withheld in this summary");
      expect(text()).not.toContain("orig.jpg");
      expect(text()).not.toContain("leak photo.jpg");
    });

    it("masks a malformed email fully", () => {
      render(<TraceReport r={{ ...found, recipient_email: "noatsign" } as never} variant="simple" />);
      expect(text()).toContain("***");
      expect(text()).not.toContain("noatsign");
    });

    it("describes the re-share chain and alterations", () => {
      render(<TraceReport r={foundAligned} variant="simple" />);
      expect(text()).toContain("re-shared by b@x.com, then c@y.com");
      expect(text()).toContain("cropped to 50% of the image; shrunk to 50%");
      expect(text()).toContain("the full original");
    });

    it("reports no match and rights summary", () => {
      render(<TraceReport r={notFound} variant="simple" />);
      expect(screen.getByRole("heading", { level: 1, hidden: true })).toHaveTextContent("No match found");
      expect(text()).toContain("No mark detected");
      expect(text()).toContain("No rights or AI opt-out information remains");
    });

    it("marks a low-confidence deep match in the summary", () => {
      render(<TraceReport r={foundLowConfidence} variant="simple" />);
      expect(text()).toContain("Detection methodDeep Semantic Neural Layer (low confidence)");
      expect(text()).toContain("low confidence and should be confirmed another way");
      expect(text()).not.toContain("survived AI inpainting");
      expect(text()).not.toContain("survived generative AI inpainting");
    });

    it("summarises rights from XMP", () => {
      render(<TraceReport r={found} variant="simple" />);
      expect(text()).toContain("Creator: Ana © Ana AI training / text-and-data-mining rights reserved.");
    });

    it("counts a C2PA mining reservation as rights reserved", () => {
      const r = { ...notFound, provenance: { ...provenance, training_mining: { x: "notAllowed" } } };
      render(<TraceReport r={r} variant="simple" />);
      expect(text()).toContain("AI training / text-and-data-mining rights reserved.");
    });
  });

  describe("full", () => {
    it("includes every section for an aligned match", () => {
      render(<TraceReport r={foundAligned} variant="full" />);
      const t = text();
      for (const s of [
        "Match: client@example.com", "Share ID", "share-1", "Re-shared by (custody chain)", "leak-mark",
        "Non-blind", "fine", "Geometric registration", "Aligned and decoded", "Rotation angle90°", "MirroredYes",
        "Area of original present50%", "Opened from original".slice(0, 0), "c2pa.opened — from original",
        "Other, signed by OtherCA", "— edited", "parent.jpg (parentOf)", "untitled (—)", "Not allowed",
        "✓ c1", "GPS locationPRESENT", "Other tagsLens", "Reserved (opt-out present)", "Appendix A",
      ]) expect(t).toContain(s);
      expect(t).not.toContain("Verification code");
    });

    it("labels a low-confidence deep match and drops the inpainting claims", () => {
      render(<TraceReport r={foundLowConfidence} variant="full" />);
      const t = text();
      expect(t).toContain("legacy reference turned) (low confidence)");
      expect(t).toContain("Deep Semantic Neural Layer (low confidence: matched only after turning an older reference image)");
      expect(t).not.toContain("survived AI inpainting");
      expect(t).not.toContain("BCH_SUPER ECC Valid");
    });

    it("keeps the high-confidence wording for a normal deep match", () => {
      render(<TraceReport r={foundDeep} variant="full" />);
      expect(text()).toContain("BCH_SUPER ECC Valid");
      expect(text()).not.toContain("low confidence");
    });

    it("reports a direct match without registration", () => {
      render(<TraceReport r={found} variant="full" />);
      expect(text()).toContain("Blind: decoded directly");
      expect(text()).toContain("fine or coarse (direct)");
      expect(text()).not.toContain("Geometric registration");
    });

    it("reports no match and missing metadata", () => {
      render(<TraceReport r={notFound} variant="full" />);
      const t = text();
      for (const s of ["No identifier matching", "Originals compared (registration)7", "No original matched",
        "No C2PA manifest present", "No EXIF metadata present", "No XMP metadata present", "Not present"])
        expect(t).toContain(s);
    });

    it("shows registration errors and unneeded registration", () => {
      const { rerender } = render(<TraceReport r={{ ...notFound, registration: { attempted: true, error: true } }} variant="full" />);
      expect(text()).toContain("Error during registration");
      rerender(<TraceReport r={{ ...notFound, registration: { attempted: false } }} variant="full" />);
      expect(text()).toContain("Not needed");
    });

    it("labels development certificates and other issues", () => {
      const r = { ...found, provenance: { ...provenance, issues: ["signingCredential.untrusted"] } };
      const { rerender } = render(<TraceReport r={r} variant="full" />);
      expect(text()).toContain("(development certificate)");
      expect(text()).toContain("✗ signingCredential.untrusted");
      rerender(<TraceReport r={{ ...r, provenance: { ...provenance, issues: ["bad"] } }} variant="full" />);
      expect(text()).toContain("Trustbad");
    });

    it("describes EXIF without GPS and XMP without opt-out", () => {
      render(<TraceReport r={{ ...found, exif: { ...found.exif, gps: false }, xmp: { ...found.xmp, ai_opt_out: false } }} variant="full" />);
      expect(text()).toContain("Present, no GPS");
      expect(text()).toContain("Present, no AI opt-out");
    });
  });
});
