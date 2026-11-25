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
    await userEvent.click(screen.getByRole("button", { name: "Download" }));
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
    mockFetch([
      { method: "POST", path: "/shares/claim", body: { ...claim, proof: true } },
      { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
      { method: "POST", path: "/shares/items", body: { items: [item("a")], proof: false } },
    ]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText(/Every copy is uniquely watermarked to you/)).toBeInTheDocument();
    expect(screen.queryByText(/preview proofs/)).toBeNull();
  });

  it("keeps downloading the rest of a gallery when one file fails", async () => {
    const f = mockFetch([
      { method: "POST", path: "/shares/claim", body: { ...claim, gallery: true, items: 3 } },
      { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
      { method: "POST", path: "/shares/items", body: { items: [item("a"), item("b"), item("c")] } },
      { method: "POST", path: "/shares/preview", body: {} },
    ]);
    const download = vi.fn(async (_url: string, init: RequestInit) => {
      const failing = JSON.parse(String(init.body)).package_id === "b";
      return new Response(failing ? JSON.stringify({ detail: "boom" }) : "x", { status: failing ? 503 : 200 });
    });
    const base = f.getMockImplementation()!;
    f.mockImplementation(async (url: string, init: RequestInit = {}) =>
      url.endsWith("/shares/download") ? download(url, init) : base(url, init),
    );
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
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
    mockFetch([
      { method: "POST", path: "/shares/claim", body: claim },
      { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
      { method: "POST", path: "/shares/items", body: { items: [item("a")] } },
      { method: "POST", path: "/shares/download", status: 401, body: { detail: "Invalid or expired token" } },
    ]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    await userEvent.click(await screen.findByRole("button", { name: "Download" }));
    expect(await screen.findByText(/download session has expired/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Code sent to/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send a new code" })).toBeInTheDocument();
  });

  it("shows download errors", async () => {
    mockFetch([
      { method: "POST", path: "/shares/claim", body: claim },
      { method: "POST", path: "/shares/claim/verify", body: { download_token: "dt" } },
      { method: "POST", path: "/shares/items", body: { items: [item("a")] } },
      { method: "POST", path: "/shares/download", status: 403, body: { detail: "Limit reached" } },
    ]);
    render(<SharePage />);
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText(/Code sent to/), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    await userEvent.click(await screen.findByRole("button", { name: "Download" }));
    expect(await screen.findByText("Limit reached")).toBeInTheDocument();
  });
});
