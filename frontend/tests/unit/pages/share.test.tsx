import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SharePage from "@/app/share/page";
import { bodyOf, mockFetch } from "../../helpers";

const claim = { title: "Wedding", gallery: false, items: 1, proof: false, code_sent_to: "c***@x.com", downloads_per_file: 1 };
const item = (id: string, over = {}) => ({ package_id: id, file_name: `${id}.jpg`, file_size_bytes: 2048, downloads_left: 2, is_image: true, ...over });

let click: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  history.replaceState(null, "", "/share#tok123");
});
afterEach(() => history.replaceState(null, "", "/"));

type Routes = Parameters<typeof mockFetch>[0];

/** Mock the claim → verify → items flow (plus `extra` routes), then walk through it. */
async function verifyWith(c: typeof claim, items: ReturnType<typeof item>[], extra: Routes = [], itemsExtra = {}) {
  const f = mockFetch([
    { method: "POST", path: "/shares/claim", body: c },
    { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
    { method: "POST", path: "/shares/items", body: { items, ...itemsExtra } },
    ...extra,
  ]);
  render(<SharePage />);
  await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
  await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  return f;
}

/** A single-file share whose download answers `status`; clicks Download. */
async function downloadFailing(status: number, detail: string) {
  await verifyWith(claim, [item("a")], [{ method: "POST", path: "/shares/download", status, body: { detail } }]);
  await userEvent.click(await screen.findByRole("button", { name: "Download" }));
}

async function toItems(c = claim, items = [item("a")]) {
  const f = mockFetch([
    { method: "POST", path: "/shares/claim", body: c },
    { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
    { method: "POST", path: "/shares/items", body: { items } },
    { method: "POST", path: "/shares/download", body: {} },
    { method: "POST", path: "/shares/preview", body: {} },
  ]);
  render(<SharePage />);
  await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
  await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  return f;
}

describe("SharePage", () => {
  it("reports an incomplete link and never calls the API", () => {
    history.replaceState(null, "", "/share");
    const f = mockFetch([]);
    render(<SharePage />);
    expect(screen.getByText(/This link is incomplete/)).toBeInTheDocument();
    expect(f).not.toHaveBeenCalled();
  });

  it("removes the token from the address bar", () => {
    mockFetch([]);
    render(<SharePage />);
    expect(window.location.hash).toBe("");
    expect(screen.getByRole("button", { name: "Email me a code" })).toBeInTheDocument();
  });

  it("claims, verifies and downloads a single file", async () => {
    const f = await toItems();
    expect(bodyOf(f, "/shares/claim")).toEqual({ token: "tok123" });
    expect(bodyOf(f, "/shares/claim/verify")).toEqual({ token: "tok123", code: "123456" });
    expect(bodyOf(f, "/shares/items")).toEqual({ token: "tok123", download_token: "dt" });
    expect(await screen.findByText(/a\.jpg · 2\.0 KB · 2 downloads left/)).toBeInTheDocument();
    expect(screen.getByText(/uniquely watermarked to you/)).toBeInTheDocument();
    expect(screen.getByText(/downloaded 1 time\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download all" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Download" }));
    await screen.findByText(/1 download left/);
    expect(bodyOf(f, "/shares/download")).toEqual({ token: "tok123", download_token: "dt", package_id: "a" });
    expect(click).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Download again" }));
    expect(await screen.findByText(/0 downloads left/)).toBeInTheDocument();
  });

  it("a free repeat leaves the count alone", async () => {
    const f = await toItems();
    const base = f.getMockImplementation()!;
    f.mockImplementation(async (url: string, init: RequestInit = {}) =>
      url.endsWith("/shares/download")
        ? new Response("x", { headers: { "X-CST-Download-Counted": "0" } })
        : base(url, init),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Download" }));
    expect(await screen.findByRole("button", { name: "Download again" })).toBeInTheDocument();
    expect(screen.getByText(/2 downloads left/)).toBeInTheDocument();
  });

  it("shows Limit reached for a file used up before this session", async () => {
    await toItems(claim, [item("a", { downloads_left: 0 })]);
    expect(await screen.findByRole("button", { name: "Limit reached" })).toBeDisabled();
  });

  it("can resend the code and shows errors", async () => {
    const f = mockFetch([
      { method: "POST", path: "/shares/claim", body: claim },
      { method: "POST", path: "/shares/claim/verify", status: 400, body: { detail: "Wrong code" } },
    ]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.click(await screen.findByRole("button", { name: "Send a new code" }));
    await waitFor(() => expect(f.mock.calls.filter(([u]) => u.endsWith("/shares/claim"))).toHaveLength(2));
    await userEvent.type(screen.getByLabelText(/Code sent to c\*\*\*@x.com/), "000000");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText("Wrong code")).toBeInTheDocument();
  });

  it("shows claim errors", async () => {
    mockFetch([{ method: "POST", path: "/shares/claim", status: 410, body: { detail: "Link expired" } }]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByText("Link expired")).toBeInTheDocument();
  });

  it("shows a proof gallery with previews and downloads all", async () => {
    const f = await toItems(
      { ...claim, gallery: true, items: 3, proof: true, downloads_per_file: 2 },
      [item("a"), item("b", { downloads_left: 0 }), item("c", { is_image: false, file_name: "doc.pdf" })],
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Secure download" })).toBeInTheDocument();
    expect(screen.getByText("Protected gallery")).toBeInTheDocument();
    expect(screen.getByText(/preview proofs/)).toBeInTheDocument();
    expect(screen.getByText(/downloaded 2 times\./)).toBeInTheDocument();
    expect(await screen.findByAltText("a.jpg")).toHaveAttribute("src", "blob:mock");
    expect(screen.getByText("PDF")).toBeInTheDocument();
    expect(f.mock.calls.filter(([u]) => u.endsWith("/shares/preview"))).toHaveLength(2);

    await userEvent.click(screen.getByRole("button", { name: "Download all" }));
    await waitFor(() => expect(f.mock.calls.filter(([u]) => u.endsWith("/shares/download"))).toHaveLength(2));
    await screen.findByRole("button", { name: "Download all" });
  });

  it("only promises a watermark for files that get one", async () => {
    await toItems(claim, [item("a", { watermarked: false }), item("b", { watermarked: false })]);
    expect(await screen.findByText(/delivered exactly as the sender uploaded them/)).toBeInTheDocument();
    expect(screen.queryByText(/Every copy is uniquely watermarked/)).toBeNull();
  });

  it("describes a mixed share of watermarked images and other files", async () => {
    await toItems(claim, [item("a", { watermarked: true }), item("c", { is_image: false, file_name: "doc.pdf", watermarked: false })]);
    expect(await screen.findByText(/Images are uniquely watermarked to you; other files are delivered as uploaded/)).toBeInTheDocument();
  });

  it("uses the share's current mode from /shares/items, not the claim", async () => {
    await verifyWith({ ...claim, proof: true }, [item("a")], [], { proof: false });
    expect(await screen.findByText(/Every copy is uniquely watermarked to you/)).toBeInTheDocument();
    expect(screen.queryByText(/preview proofs/)).toBeNull();
  });

  it("keeps downloading the rest of a gallery when one file fails", async () => {
    const f = await verifyWith({ ...claim, gallery: true, items: 3 }, [item("a"), item("b"), item("c")], [
      { method: "POST", path: "/shares/preview", body: {} },
    ]);
    // Only file "b" fails to download
    const download = vi.fn(async (_url: string, init: RequestInit) => {
      const failing = JSON.parse(String(init.body)).package_id === "b";
      return new Response(failing ? JSON.stringify({ detail: "boom" }) : "x", { status: failing ? 503 : 200 });
    });
    const base = f.getMockImplementation()!;
    f.mockImplementation(async (url: string, init: RequestInit = {}) =>
      url.endsWith("/shares/download") ? download(url, init) : base(url, init),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Download all" }));
    expect(await screen.findByText(/Couldn't download 1 of 3 files \(b\.jpg\)/)).toBeInTheDocument();
    expect(download).toHaveBeenCalledTimes(3);
  });

  it("shows the extension when a preview fails", async () => {
    mockFetch([
      { method: "POST", path: "/shares/claim", body: { ...claim, gallery: true } },
      { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
      { method: "POST", path: "/shares/items", body: { items: [item("a"), item("b")] } },
      { method: "POST", path: "/shares/preview", status: 500 },
    ]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    await waitFor(() => expect(screen.getAllByText("JPG")).toHaveLength(2));
  });

  it("disables Download all when every file is used up", async () => {
    await toItems(claim, [item("a", { downloads_left: 0 }), item("b", { downloads_left: 0 })]);
    expect(await screen.findByRole("button", { name: "Download all" })).toBeDisabled();
  });

  it("returns to the code step when the download session expires", async () => {
    await downloadFailing(401, "Invalid or expired token");
    expect(await screen.findByText(/download session has expired/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Code sent to/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send a new code" })).toBeInTheDocument();
  });

  it("shows download errors", async () => {
    await downloadFailing(403, "Limit reached");
    expect(await screen.findByText("Limit reached")).toBeInTheDocument();
  });

  it("keeps the link across a reload of the tab", async () => {
    mockFetch([{ method: "POST", path: "/shares/claim", body: claim }]);
    const first = render(<SharePage />);
    expect(window.location.hash).toBe("");
    first.unmount();
    // The phone reloads the tab: the address bar no longer has the token
    const f = mockFetch([{ method: "POST", path: "/shares/claim", body: claim }]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(bodyOf(f, "/shares/claim")).toEqual({ token: "tok123" });
  });

  it("drops punctuation copied along with the link", async () => {
    history.replaceState(null, "", "/share#tok123).");
    const f = mockFetch([{ method: "POST", path: "/shares/claim", body: claim }]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(bodyOf(f, "/shares/claim")).toEqual({ token: "tok123" });
  });

  it("calls a malformed link incomplete instead of showing a validation error", async () => {
    mockFetch([{ method: "POST", path: "/shares/claim", status: 422, body: { detail: [{ msg: "String should have at least 20 characters" }] } }]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByText(/This link is incomplete/)).toBeInTheDocument();
  });

  it("accepts a pasted code with spaces in it", async () => {
    const f = mockFetch([
      { method: "POST", path: "/shares/claim", body: claim },
      { method: "POST", path: "/shares/claim/verify", status: 400, body: { detail: "Wrong code" } },
    ]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    const input = await screen.findByLabelText(/Code sent to/);
    await userEvent.click(input);
    await userEvent.paste("123 456");
    expect(input).toHaveValue("123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    await screen.findByText("Wrong code");
    expect(bodyOf(f, "/shares/claim/verify")).toEqual({ token: "tok123", code: "123456" });
  });

  it("clears the typed code when a new one is sent", async () => {
    mockFetch([{ method: "POST", path: "/shares/claim", body: claim }]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText(/Code sent to/), "111");
    await userEvent.click(screen.getByRole("button", { name: "Send a new code" }));
    await waitFor(() => expect(screen.getByLabelText(/Code sent to/)).toHaveValue(""));
  });

  it("offers to reload the file list when it fails after the code was accepted", async () => {
    const f = mockFetch([
      { method: "POST", path: "/shares/claim", body: claim },
      { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
      { method: "POST", path: "/shares/items", status: 500, body: { detail: "boom" } },
    ]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    await screen.findByText(/list of files didn't load/);

    const ok = mockFetch([{ method: "POST", path: "/shares/items", body: { items: [item("a")] } }]);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/a\.jpg · 2\.0 KB/)).toBeInTheDocument();
    expect(bodyOf(ok, "/shares/items")).toEqual({ token: "tok123", download_token: "dt" });
    expect(f.mock.calls.filter(([u]) => u.endsWith("/shares/claim/verify"))).toHaveLength(1);
  });
});
