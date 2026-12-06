import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SharePanel from "@/components/SharePanel";
import { bodyOf, mockFetch } from "../../helpers";

const share = (over = {}) => ({
  share_id: "s1", recipient_email: "c@x.com", title: "Wedding", status: "ACTIVE", max_downloads: 3,
  expires_at: "2030-01-01T00:00:00Z", mode: "proof", proof_px: 1200, gallery: false, items: 1, downloads: 1, ...over,
});

const props = () => ({ onChanged: vi.fn(), onError: vi.fn() });

beforeEach(() => { vi.stubGlobal("confirm", vi.fn(() => true)); });

describe("SharePanel email verification", () => {
  it("disables emailing the link for an unverified account and creates a link-only share", async () => {
    const f = mockFetch([
      { path: "/auth/me", body: { email: "a@b.c", email_verified: false } },
      { path: /^\/shares\?/, body: [] },
      { method: "POST", path: "/shares", body: { link: "https://x/share#tok", emailed: false } },
    ]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    // Re-queried: the checkbox re-mounts once the status is known
    const box = () => screen.getByRole("checkbox", { name: "Email the link to the recipient" });
    await waitFor(() => expect(box()).toBeDisabled());
    expect(box()).not.toBeChecked();
    expect(screen.getByText(/Verify your email address to have links emailed/)).toBeInTheDocument();
    await userEvent.type(screen.getByPlaceholderText("client@example.com"), "c@x.com");
    await userEvent.click(screen.getByRole("button", { name: "Create link" }));
    expect(await screen.findByText("https://x/share#tok")).toBeInTheDocument();
    expect(bodyOf(f, "/shares")).toMatchObject({ email_link: false });
  });

  it("keeps emailing enabled for a verified account", async () => {
    mockFetch([{ path: "/auth/me", body: { email: "a@b.c", email_verified: true } }, { path: /^\/shares\?/, body: [] }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    const box = await screen.findByRole("checkbox", { name: "Email the link to the recipient" });
    expect(box).toBeEnabled();
    expect(box).toBeChecked();
    expect(screen.queryByText(/Verify your email address to have links emailed/)).toBeNull();
  });

  it("explains a 403 for an emailed share instead of reporting an error", async () => {
    const p = props();
    mockFetch([
      { path: /^\/shares\?/, body: [] },
      { method: "POST", path: "/shares", status: 403, body: { detail: "Verify your email address to send shares by email" } },
    ]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...p} />);
    await userEvent.type(screen.getByPlaceholderText("client@example.com"), "c@x.com");
    await userEvent.click(screen.getByRole("button", { name: "Create link" }));
    expect(await screen.findByText(/Verify your email address to send shares by email\. Untick/)).toBeInTheDocument();
    expect(p.onError).not.toHaveBeenCalled();
  });

  it("says why a new link was not emailed", async () => {
    mockFetch([
      { path: /^\/shares\?/, body: [share()] },
      { method: "POST", path: "/shares/s1/rotate",
        body: { link: "https://x/share#new", emailed: false, email_blocked: "Verify your email address to send shares by email" } },
    ]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    await userEvent.click(await screen.findByRole("button", { name: "New link" }));
    expect(await screen.findByText("https://x/share#new")).toBeInTheDocument();
    expect(screen.getByText(/verify your email address to send shares by email/)).toBeInTheDocument();
  });
});

describe("SharePanel", () => {
  it("loads existing shares for a file", async () => {
    const f = mockFetch([{ path: "/shares?package_id=p1", body: [share()] }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    expect(await screen.findByText("c@x.com")).toBeInTheDocument();
    expect(screen.getByText("proof 1200px")).toBeInTheDocument();
    expect(screen.getByText("1 / 3")).toBeInTheDocument();
    expect(f).toHaveBeenCalledWith("http://api.test/shares?package_id=p1", expect.anything());
  });

  it("renders the Share header with filename, close button, and forensic watermark switch", async () => {
    mockFetch([{ path: /^\/shares\?/, body: [] }]);
    const onClose = vi.fn();
    const onToggleWatermark = vi.fn();
    render(
      <SharePanel
        target={{ kind: "file", id: "p1", name: "harbour_dawn.tif", isImage: true, watermarkEnabled: true }}
        onClose={onClose}
        onToggleWatermark={onToggleWatermark}
        {...props()}
      />,
    );
    expect(await screen.findByRole("heading", { name: "Share “harbour_dawn.tif”" })).toBeInTheDocument();
    const toggle = screen.getByRole("switch", { name: "Forensic watermark" });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await userEvent.click(toggle);
    expect(onToggleWatermark).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("uses folder query and gallery labels for folders", async () => {
    mockFetch([{ path: "/shares?folder_id=f1", body: [share({ gallery: true, items: 4, downloads: 2 })] }]);
    render(<SharePanel target={{ kind: "folder", id: "f1" }} {...props()} />);
    expect(await screen.findByText("4 files")).toBeInTheDocument();
    expect(screen.getByText("2 total · 3/file")).toBeInTheDocument();
    expect(screen.getByText(/Shares every ready file/)).toBeInTheDocument();
    expect(screen.getByText("Downloads per file")).toBeInTheDocument();
  });

  it("shows gallery origin on a file's share list", async () => {
    mockFetch([{ path: /^\/shares\?/, body: [share({ gallery: true })] }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    expect(await screen.findByText(/via gallery “Wedding”/)).toBeInTheDocument();
  });

  it("hides proof options for non-images", async () => {
    mockFetch([{ path: /^\/shares\?/, body: [] }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: false }} {...props()} />);
    expect(screen.queryByText("Send as")).toBeNull();
    expect(screen.queryByText("Proof size")).toBeNull();
  });

  it("creates a proof share and shows the one-time link", async () => {
    const p = props();
    const f = mockFetch([
      { path: /^\/shares\?/, body: [] },
      { method: "POST", path: "/shares", body: { link: "https://x/share#tok", emailed: true } },
    ]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...p} />);
    await userEvent.type(screen.getByPlaceholderText("client@example.com"), "c@x.com");
    await userEvent.click(screen.getByRole("button", { name: "Create link" }));
    expect(await screen.findByText("https://x/share#tok")).toBeInTheDocument();
    expect(screen.getByText(/Link emailed to/)).toBeInTheDocument();
    const body = bodyOf(f, "/shares");
    expect(body).toMatchObject({ package_id: "p1", recipient_email: "c@x.com", max_downloads: 3, email_link: true, mode: "proof", proof_px: 1200 });
    expect(new Date(body.expires_at).getTime()).toBeGreaterThan(Date.now() + 6 * 86_400_000);
    expect(p.onChanged).toHaveBeenCalled();
  });

  it("creates an original folder share without proof_px, not emailed", async () => {
    const f = mockFetch([
      { path: /^\/shares\?/, body: [] },
      { method: "POST", path: "/shares", body: { link: "L", emailed: false } },
    ]);
    render(<SharePanel target={{ kind: "folder", id: "f1" }} {...props()} />);
    await userEvent.selectOptions(screen.getByDisplayValue("Proofs (images only)"), "original");
    expect(screen.queryByText("Proof size")).toBeNull();
    await userEvent.type(screen.getByPlaceholderText("client@example.com"), "c@x.com");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Create link" }));
    expect(await screen.findByText("was not emailed")).toBeInTheDocument();
    const body = bodyOf(f, "/shares");
    expect(body).toMatchObject({ folder_id: "f1", mode: "original", email_link: false });
    expect(body.proof_px).toBeUndefined();
  });

  it("reports create errors", async () => {
    const p = props();
    mockFetch([{ path: /^\/shares\?/, body: [] }, { method: "POST", path: "/shares", status: 400, body: { detail: "nope" } }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...p} />);
    await userEvent.type(screen.getByPlaceholderText("client@example.com"), "c@x.com");
    await userEvent.click(screen.getByRole("button", { name: "Create link" }));
    await waitFor(() => expect(p.onError).toHaveBeenCalledWith(expect.objectContaining({ message: "nope" })));
  });

  it("copies the issued link", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mockFetch([{ path: /^\/shares\?/, body: [share()] }, { method: "POST", path: "/shares/s1/rotate", body: { link: "NEW", emailed: true } }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    await userEvent.click(await screen.findByRole("button", { name: "New link" }));
    expect(await screen.findByText("NEW")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Copy link" }));
    expect(writeText).toHaveBeenCalledWith("NEW");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("selects the link for a manual copy when the clipboard refuses, then resets the button", async () => {
    const writeText = vi.fn(async () => { throw new Error("denied"); });
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mockFetch([{ path: /^\/shares\?/, body: [share()] }, { method: "POST", path: "/shares/s1/rotate", body: { link: "NEW", emailed: true } }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    await userEvent.click(await screen.findByRole("button", { name: "New link" }));
    await userEvent.click(await screen.findByRole("button", { name: "Copy link" }));
    expect(await screen.findByRole("button", { name: /Couldn't copy/ })).toBeInTheDocument();
    expect(window.getSelection()?.toString()).toBe("NEW");
    await waitFor(() => expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument(), { timeout: 7000 });
  }, 10000);

  it("says Copied only for a moment", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mockFetch([{ path: /^\/shares\?/, body: [share()] }, { method: "POST", path: "/shares/s1/rotate", body: { link: "NEW", emailed: true } }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    await userEvent.click(await screen.findByRole("button", { name: "New link" }));
    await userEvent.click(await screen.findByRole("button", { name: "Copy link" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument(), { timeout: 3000 });
  });

  it("does nothing when a confirm is cancelled", async () => {
    vi.stubGlobal("confirm", vi.fn(() => false));
    const f = mockFetch([{ path: /^\/shares\?/, body: [share()] }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    for (const n of ["New link", "Release originals", "Revoke"]) await userEvent.click(await screen.findByRole("button", { name: n }));
    // Only the share list was fetched (plus the verification status lookup)
    expect(f.mock.calls.filter(([u]) => !String(u).endsWith("/auth/me"))).toHaveLength(1);
  });

  it("reports rotate errors", async () => {
    const p = props();
    mockFetch([{ path: /^\/shares\?/, body: [share()] }, { method: "POST", path: "/shares/s1/rotate", status: 500 }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...p} />);
    await userEvent.click(await screen.findByRole("button", { name: "New link" }));
    await waitFor(() => expect(p.onError).toHaveBeenCalled());
  });

  it("releases originals and revokes", async () => {
    const p = props();
    const f = mockFetch([{ path: /^\/shares\?/, body: [share({ gallery: true })] }, { method: "PATCH", path: "/shares/s1" }]);
    render(<SharePanel target={{ kind: "folder", id: "f1" }} {...p} />);
    await userEvent.click(await screen.findByRole("button", { name: "Release originals" }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("every image"));
    expect(bodyOf(f, "/shares/s1", "PATCH")).toEqual({ mode: "original" });
    await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
    const patches = f.mock.calls.filter(([, i]) => i?.method === "PATCH").map(([, i]) => JSON.parse(String(i!.body)));
    expect(patches[1]).toEqual({ status: "REVOKED" });
    await waitFor(() => expect(p.onChanged).toHaveBeenCalled());
  });

  it("hides actions for inactive shares and release for originals", async () => {
    mockFetch([{ path: /^\/shares\?/, body: [share({ status: "REVOKED" }), share({ share_id: "s2", mode: "original" })] }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...props()} />);
    await screen.findByText("REVOKED");
    expect(screen.getAllByRole("button", { name: "Revoke" })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Release originals" })).toBeNull();
  });

  it("calls onError when loading fails", async () => {
    const p = props();
    mockFetch([{ path: /^\/shares\?/, status: 500 }]);
    render(<SharePanel target={{ kind: "file", id: "p1", isImage: true }} {...p} />);
    await waitFor(() => expect(p.onError).toHaveBeenCalled());
  });
});
