import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AccountPage from "@/app/account/page";
import DashboardPage from "@/app/dashboard/page";
import SharePage from "@/app/share/page";
import { nav } from "../setup";
import { db, EMAIL_CODE, seedFile, seedUser, useFakeApi } from "./fakeApi";

useFakeApi();

const row = (name: string) => screen.getByText(name).closest("li") as HTMLElement;

beforeEach(() => {
  vi.stubGlobal("confirm", vi.fn(() => true));
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
});

/** Photographer creates a link for a file from My files; returns the one-time link. */
async function createLink(fileName: string, opts: { email?: string; downloads?: string; original?: boolean } = {}) {
  render(<DashboardPage />);
  await userEvent.click(within(await screen.findByText(fileName).then(() => row(fileName))).getByRole("button", { name: "Share" }));
  const r = within(row(fileName));
  await userEvent.type(r.getByPlaceholderText("client@example.com"), opts.email ?? "client@mail.com");
  if (opts.downloads) {
    await userEvent.clear(r.getByLabelText("Downloads"));
    await userEvent.type(r.getByLabelText("Downloads"), opts.downloads);
  }
  if (opts.original) await userEvent.selectOptions(r.getByDisplayValue("Proof"), "original");
  await userEvent.click(r.getByRole("button", { name: "Create link" }));
  const link = (await r.findByText(/^http:\/\/localhost:3000\/share#/)).textContent!;
  cleanup();
  return link;
}

/** Client opens the link, gets the email code and reaches the file list. */
async function openAsClient(link: string, code = EMAIL_CODE) {
  history.replaceState(null, "", `/share${link.slice(link.indexOf("#"))}`);
  render(<SharePage />);
  await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
  await userEvent.type(await screen.findByLabelText(/Code sent to/), code);
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
}

describe("Upload and share", () => {
  it("upload with rights → file becomes ready → share → recipient downloads → sender sees the download", async () => {
    seedUser();
    // The page uploads with XHR straight to storage. MSW's XHR interceptor can't read
    // jsdom File objects, so this stand-in does the same PUT through fetch (still via MSW).
    vi.stubGlobal("XMLHttpRequest", class {
      status = 0;
      upload: { onprogress?: (e: unknown) => void } = {};
      onload?: () => void;
      onerror?: () => void;
      private url = "";
      open(_m: string, url: string) { this.url = url; }
      async send(file: File) {
        try {
          const res = await fetch(this.url, { method: "PUT", body: await file.text() });
          this.upload.onprogress?.({ lengthComputable: true, loaded: file.size, total: file.size });
          this.status = res.status;
          this.onload?.();
        } catch { this.onerror?.(); }
      }
    });
    render(<DashboardPage />);
    await screen.findByText("This folder is empty");
    await userEvent.click(screen.getByLabelText(/I own the images/));
    await userEvent.click(screen.getByLabelText(/I agree to the/));
    await userEvent.upload(document.querySelector("input[type=file]") as HTMLInputElement, new File(["jpeg"], "bride.jpg"));

    // Shows as PROCESSING, then the page's polling picks up READY
    expect(await screen.findByText("PROCESSING")).toBeInTheDocument();
    await waitFor(() => expect(within(row("bride.jpg")).getByRole("button", { name: "Share" })).toBeInTheDocument(), { timeout: 5000 });
    expect(db.files[0]).toMatchObject({ file_name: "bride.jpg", shareable: true, status: "READY" });
    cleanup();

    const link = await createLink("bride.jpg", { downloads: "2" });
    expect(db.shares[0]).toMatchObject({ recipient_email: "client@mail.com", max_downloads: 2, mode: "proof" });

    await openAsClient(link);
    expect(await screen.findByText(/bride\.jpg · 4 B · 2 downloads left/)).toBeInTheDocument();
    expect(screen.getByText(/preview proofs/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(await screen.findByText(/1 download left/)).toBeInTheDocument();
    cleanup();

    // Back on My files: the file is marked shared and the share shows 1 download
    render(<DashboardPage />);
    expect(await screen.findByText("Shared · 1")).toBeInTheDocument();
    await userEvent.click(within(row("bride.jpg")).getByRole("button", { name: "Share" }));
    expect(await within(row("bride.jpg")).findByText("1 / 2")).toBeInTheDocument();
  });

  it("files uploaded without confirming rights can't be shared until confirmed", async () => {
    seedUser();
    seedFile("unconfirmed.jpg", { shareable: false });
    render(<DashboardPage />);
    const r = within(await screen.findByText("unconfirmed.jpg").then(() => row("unconfirmed.jpg")));
    expect(r.getByText("Not shareable")).toBeInTheDocument();
    expect(r.queryByRole("button", { name: "Share" })).toBeNull();
    await userEvent.click(r.getByRole("button", { name: "Confirm rights" }));
    for (const c of r.getAllByRole("checkbox")) await userEvent.click(c);
    await userEvent.click(r.getByRole("button", { name: "Confirm and make shareable" }));
    expect(await r.findByRole("button", { name: "Share" })).toBeInTheDocument();
    expect(r.queryByText("Not shareable")).toBeNull();
  });

  it("the download limit is enforced end to end", async () => {
    seedUser();
    seedFile("bride.jpg");
    const link = await createLink("bride.jpg", { downloads: "1", original: true });
    await openAsClient(link);
    expect(await screen.findByText(/uniquely watermarked to you/)).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Download" }));
    expect(await screen.findByText(/0 downloads left/)).toBeInTheDocument();
    // A broken download can be retried in the same session (the server doesn't count it again)
    expect(screen.getByRole("button", { name: "Download again" })).toBeEnabled();
    expect(db.deliveries).toHaveLength(1);
  });

  it("a wrong email code does not unlock the files", async () => {
    seedUser();
    seedFile("bride.jpg");
    const link = await createLink("bride.jpg");
    await openAsClient(link, "111111");
    expect(await screen.findByText("Wrong or expired code")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
  });

  it("revoking a link stops it working for the client", async () => {
    seedUser();
    seedFile("bride.jpg");
    const link = await createLink("bride.jpg");
    render(<DashboardPage />);
    await userEvent.click(within(await screen.findByText("bride.jpg").then(() => row("bride.jpg"))).getByRole("button", { name: "Share" }));
    await userEvent.click(await within(row("bride.jpg")).findByRole("button", { name: "Revoke" }));
    expect(await within(row("bride.jpg")).findByText("REVOKED")).toBeInTheDocument();
    cleanup();

    history.replaceState(null, "", `/share${link.slice(link.indexOf("#"))}`);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByText("This link has been revoked")).toBeInTheDocument();
  });

  it("'New link' replaces the old one: the old link stops working", async () => {
    seedUser();
    seedFile("bride.jpg");
    const oldLink = await createLink("bride.jpg");
    render(<DashboardPage />);
    await userEvent.click(within(await screen.findByText("bride.jpg").then(() => row("bride.jpg"))).getByRole("button", { name: "Share" }));
    await userEvent.click(await within(row("bride.jpg")).findByRole("button", { name: "New link" }));
    const newLink = (await within(row("bride.jpg")).findByText(/^http:\/\/localhost:3000\/share#/)).textContent!;
    expect(newLink).not.toBe(oldLink);
    cleanup();

    history.replaceState(null, "", `/share${oldLink.slice(oldLink.indexOf("#"))}`);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByText("This link is not valid")).toBeInTheDocument();
    cleanup();

    await openAsClient(newLink);
    expect(await screen.findByRole("button", { name: "Download" })).toBeEnabled();
  });

  it("releasing originals switches the client from proofs to originals", async () => {
    seedUser();
    seedFile("bride.jpg");
    const link = await createLink("bride.jpg");
    render(<DashboardPage />);
    await userEvent.click(within(await screen.findByText("bride.jpg").then(() => row("bride.jpg"))).getByRole("button", { name: "Share" }));
    await userEvent.click(await within(row("bride.jpg")).findByRole("button", { name: "Release originals" }));
    expect(await within(row("bride.jpg")).findByText("original")).toBeInTheDocument();
    cleanup();

    await openAsClient(link);
    expect(await screen.findByText(/uniquely watermarked to you/)).toBeInTheDocument();
    expect(screen.queryByText(/preview proofs/)).toBeNull();
  });

  it("a folder shared as a gallery includes its subfolders", async () => {
    seedUser();
    vi.stubGlobal("prompt", vi.fn().mockReturnValueOnce("Wedding").mockReturnValueOnce("Ceremony"));
    render(<DashboardPage />);
    await screen.findByText("This folder is empty");
    await userEvent.click(screen.getByRole("button", { name: "New folder" }));
    expect(await screen.findByText("Wedding")).toBeInTheDocument();
    const wedding = db.folders[0].folder_id;
    cleanup();

    // Inside the folder: add a subfolder, put files in both
    nav.params = new URLSearchParams({ folder: wedding });
    render(<DashboardPage />);
    await within(await screen.findByRole("navigation", { name: "Folder path" })).findByRole("button", { name: "Wedding" });
    await userEvent.click(screen.getByRole("button", { name: "New folder" }));
    expect(await screen.findByText("Ceremony")).toBeInTheDocument();
    seedFile("rings.jpg", { folder_id: wedding });
    seedFile("vows.jpg", { folder_id: db.folders[1].folder_id });
    cleanup();

    render(<DashboardPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Share this folder" }));
    const panel = within((await screen.findByText(/as a gallery/)).closest("section")!);
    await userEvent.type(panel.getByPlaceholderText("client@example.com"), "client@mail.com");
    await userEvent.click(panel.getByRole("button", { name: "Create link" }));
    const link = (await panel.findByText(/^http:\/\/localhost:3000\/share#/)).textContent!;
    cleanup();

    await openAsClient(link);
    expect(await screen.findByText("Protected gallery")).toBeInTheDocument();
    expect(screen.getByText("rings.jpg")).toBeInTheDocument();
    expect(screen.getByText("vows.jpg")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Download all" }));
    await waitFor(() => expect(db.deliveries).toHaveLength(2));
  });

  it("deleting a file kills its share links", async () => {
    seedUser();
    seedFile("bride.jpg");
    const link = await createLink("bride.jpg");
    render(<DashboardPage />);
    await userEvent.click(within(await screen.findByText("bride.jpg").then(() => row("bride.jpg"))).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.queryByText("bride.jpg")).toBeNull());
    cleanup();

    history.replaceState(null, "", `/share${link.slice(link.indexOf("#"))}`);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByText("This link has been revoked")).toBeInTheDocument();
  });

  it("deactivating the account pauses links; reactivating restores them", async () => {
    const email = seedUser();
    seedFile("bride.jpg");
    const link = await createLink("bride.jpg");
    const password = db.users.get(email)!.password;

    render(<AccountPage />);
    await userEvent.type(await screen.findByPlaceholderText("Your password"), password);
    await userEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText("Your account is deactivated")).toBeInTheDocument();
    cleanup();

    history.replaceState(null, "", `/share${link.slice(link.indexOf("#"))}`);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByText("This link is not active")).toBeInTheDocument();
    cleanup();

    render(<AccountPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Reactivate" }));
    expect(await screen.findByText("Reactivated.")).toBeInTheDocument();
    cleanup();

    await openAsClient(link);
    expect(await screen.findByRole("button", { name: "Download" })).toBeEnabled();
  });
});
