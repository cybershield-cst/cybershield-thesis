import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ReportsPage from "@/app/reports/page";
import SettingsPage from "@/app/settings/page";
import TracePage from "@/app/trace/page";
import { nav } from "../setup";
import { db, seedFile, seedUser, useFakeApi } from "./fakeApi";

useFakeApi();

beforeEach(() => {
  vi.stubGlobal("confirm", vi.fn(() => true));
  vi.stubGlobal("prompt", vi.fn(() => "Leak on forum"));
});

/** A delivery the fake decoder can find: a share of bride.jpg downloaded by the client. */
function seedDelivery(recipient = "client@mail.com") {
  const f = seedFile("bride.jpg");
  db.shares.push({
    share_id: "s1", token: "t", owner: db.session!, package_ids: [f.package_id], folder_id: null, recipient_email: recipient,
    title: "bride.jpg", status: "ACTIVE", max_downloads: 3, expires_at: "2030-01-01T00:00:00Z", mode: "proof", proof_px: 1200,
    downloads: { [f.package_id]: 1 }, download_token: null,
  });
  db.deliveries.push({ mark_id: "mark-42", share_id: "s1", package_id: f.package_id, at: "2026-02-01T10:00:00Z" });
}

async function trace() {
  render(<TracePage />);
  await screen.findByRole("button", { name: "Trace" });
  const input = document.querySelector("input[name=file]") as HTMLInputElement;
  await userEvent.upload(input, new File(["jpeg"], "found-online.jpg", { type: "image/jpeg" }));
  // jsdom's form validation doesn't count uploaded files, so submit directly
  fireEvent.submit(input.form!);
}

const report = () => document.querySelector(".trace-report")!.textContent!;

describe("Leak tracing", () => {
  it("trace a leak → match names the client → save → open in My reports → delete", async () => {
    seedUser();
    seedDelivery();
    await trace();
    expect(await screen.findByText("Match found")).toBeInTheDocument();
    expect(screen.getAllByText("client@mail.com").length).toBeGreaterThan(0);
    expect(screen.getByText("mark-42")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save to My reports" }));
    expect(await screen.findByRole("link", { name: /Saved · open My reports/ })).toBeInTheDocument();
    cleanup();

    render(<ReportsPage />);
    expect(await screen.findByText("Leak on forum")).toBeInTheDocument();
    expect(screen.getByText("Match")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Leak on forum" })).toBeInTheDocument();
    expect(screen.getByText("Match found")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Delete report" }));
    expect(await screen.findByText("No saved reports yet")).toBeInTheDocument();
    expect(db.reports).toHaveLength(0);
  });

  it("an image never shared gives no match", async () => {
    seedUser();
    await trace();
    expect(await screen.findByText("No match")).toBeInTheDocument();
    // Shown on screen and in the print report
    expect(screen.getAllByText("No watermark from your deliveries was found.").length).toBeGreaterThan(0);
  });

  it("report privacy set on Profile controls what the shareable report shows", async () => {
    seedUser();
    seedDelivery();

    // Default: masked email
    await trace();
    await screen.findByText("Match found");
    expect(report()).toContain("c***@mail.com");
    expect(report()).not.toContain("client@mail.com");
    cleanup();

    // Change to hidden on the Profile page
    render(<SettingsPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Hidden" }));
    await userEvent.click(screen.getByLabelText("Include the original file name"));
    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    expect(await screen.findByText(/Saved\. New downloads/)).toBeInTheDocument();
    cleanup();

    await trace();
    await screen.findByText("Match found");
    await waitFor(() => expect(report()).toContain("to a specific recipient"));
    expect(report()).not.toContain("c***@mail.com");
    expect(report()).not.toContain("bride.jpg");

    // The full forensic report still has everything
    await userEvent.click(screen.getByRole("button", { name: "Full forensic report" }));
    expect(report()).toContain("client@mail.com");
    expect(report()).toContain("bride.jpg");
  });

  it("tracing needs a session", async () => {
    seedUser("ana@studio.com", "pw", false);
    render(<TracePage />);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
  });
});
