import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DashboardPage from "@/app/dashboard/page";
import { bodyOf, json, mockFetch } from "../../helpers";
import { nav } from "../../setup";

const file = (id: string, over = {}) => ({
  package_id: id, file_name: `${id}.jpg`, file_size_bytes: 2048, status: "READY", created_at: "2026-01-01T00:00:00Z",
  active_shares: 0, folder_id: null, is_image: true, shareable: true, ...over,
});
const folder = (id: string, name: string, parent_id: string | null = null) => ({ folder_id: id, name, parent_id });

type Route = Parameters<typeof mockFetch>[0][number];
function setup(files: unknown[] = [], folders: unknown[] = [], extra: Route[] = []) {
  return mockFetch([
    ...extra,
    { path: "/auth/me", body: { email: "me@x.com" } },
    { path: /^\/folders(\?parent_id=.*)?$/, body: folders },
    { path: /^\/transfers(\?folder_id=.*)?$/, body: files },
    { path: "/folders/all", body: [folder("f1", "Weddings"), folder("f2", "2026", "f1"), folder("f3", "Clients")] },
    { path: /^\/folders\/.+\/path$/, body: [folder("f1", "Weddings")] },
    { path: /^\/shares\?/, body: [] },
    { method: "PATCH", path: /^\/(transfers|folders)\// },
    { method: "DELETE", path: /^\/(transfers|folders)\// },
    { method: "POST", path: "/folders" },
  ]);
}
const row = (name: string) => screen.getByText(name).closest("li") as HTMLElement;
const patches = (f: ReturnType<typeof mockFetch>) =>
  f.mock.calls.filter(([, i]) => i?.method === "PATCH").map(([u, i]) => [u.replace("http://api.test", ""), JSON.parse(String(i!.body))]);

beforeEach(() => {
  vi.stubGlobal("confirm", vi.fn(() => true));
  vi.stubGlobal("prompt", vi.fn(() => "New name"));
});

describe("DashboardPage", () => {
  it("redirects to login on 401", async () => {
    mockFetch([{ path: "/auth/me", status: 401 }]);
    render(<DashboardPage />);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
  });

  it("shows other API errors", async () => {
    mockFetch([{ path: "/auth/me", body: { email: "me@x.com" } }, { path: /^\/(folders|transfers)/, status: 500, body: { detail: "db down" } }]);
    render(<DashboardPage />);
    expect(await screen.findByText("db down")).toBeInTheDocument();
  });

  it("shows the empty state and drag-over hint", async () => {
    setup();
    render(<DashboardPage />);
    expect(await screen.findByText("This folder is empty")).toBeInTheDocument();
    // Encryption is server-side: the hint must not claim client-side / zero-knowledge encryption
    const hint = screen.getByText(/Every file is encrypted on our servers with its own key\./);
    expect(hint.textContent).not.toMatch(/before it|zero-knowledge|in your browser/i);
    // Who is signed in is shown by the sidebar (see SiteNav tests), not the page header
    expect(screen.getByRole("heading", { level: 1, name: "My files" })).toBeInTheDocument();
    fireEvent.dragOver(screen.getByRole("main"));
    expect(screen.getByText("Drop to upload")).toBeInTheDocument();
    fireEvent.dragLeave(screen.getByRole("main"));
    expect(screen.getByText("This folder is empty")).toBeInTheDocument();
  });

  it("lists folders and files with their state", async () => {
    setup(
      [file("a", { active_shares: 2 }), file("b", { shareable: false }), file("c", { status: "FAILED", file_name: "raw" }), file("d", { is_image: false, file_name: "doc.pdf" })],
      [folder("f1", "Weddings")],
    );
    render(<DashboardPage />);
    expect(await screen.findByText("Weddings")).toBeInTheDocument();
    expect(screen.getByText("Shared · 2")).toBeInTheDocument();
    expect(screen.getByText("Not shareable")).toBeInTheDocument();
    expect(screen.getByText("FAILED")).toBeInTheDocument();
    expect(screen.getByText("FILE")).toBeInTheDocument(); // no extension
    expect(screen.getByText("PDF")).toBeInTheDocument();
    expect(row("a.jpg").querySelector("img")).toHaveAttribute("src", "http://api.test/transfers/a/preview");
    expect(within(row("a.jpg")).getByRole("link", { name: "Download" })).toHaveAttribute("href", "http://api.test/transfers/a/content");
    expect(within(row("raw")).queryByRole("link", { name: "Download" })).toBeNull();
  });

  it("navigates into folders and via breadcrumbs", async () => {
    nav.params = new URLSearchParams({ folder: "f1" });
    const f = setup();
    render(<DashboardPage />);
    const crumbs = within(await screen.findByRole("navigation", { name: "Folder path" }));
    await userEvent.click(await crumbs.findByRole("button", { name: "Weddings" }));
    expect(nav.push).toHaveBeenCalledWith("/dashboard?folder=f1");
    await userEvent.click(crumbs.getByRole("button", { name: "My files" }));
    expect(nav.push).toHaveBeenCalledWith("/dashboard");
    expect(f.mock.calls.map(([u]) => u)).toEqual(expect.arrayContaining([
      "http://api.test/folders?parent_id=f1", "http://api.test/transfers?folder_id=f1", "http://api.test/folders/f1/path",
    ]));
  });

  it("opens a folder from the list", async () => {
    setup([], [folder("f9", "Travel")]);
    render(<DashboardPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Open Travel" }));
    expect(nav.push).toHaveBeenCalledWith("/dashboard?folder=f9");
  });

  it("creates, renames and deletes folders", async () => {
    const f = setup([], [folder("f1", "Weddings")]);
    render(<DashboardPage />);
    await userEvent.click(await screen.findByRole("button", { name: "New folder" }));
    expect(bodyOf(f, "/folders")).toEqual({ name: "New name", parent_id: null });
    await userEvent.click(within(row("Weddings")).getByRole("button", { name: "Rename" }));
    await userEvent.click(within(row("Weddings")).getByRole("button", { name: "Delete" }));
    expect(patches(f)).toContainEqual(["/folders/f1", { name: "New name" }]);
    expect(f.mock.calls.some(([u, i]) => u.endsWith("/folders/f1") && i?.method === "DELETE")).toBe(true);
  });

  it("skips folder/file actions on cancel or unchanged names", async () => {
    vi.stubGlobal("confirm", vi.fn(() => false));
    const f = setup([file("a")], [folder("f1", "Weddings")]);
    render(<DashboardPage />);
    await screen.findByText("Weddings");
    vi.stubGlobal("prompt", vi.fn(() => "  "));
    await userEvent.click(screen.getByRole("button", { name: "New folder" }));
    vi.stubGlobal("prompt", vi.fn(() => "Weddings"));
    await userEvent.click(within(row("Weddings")).getByRole("button", { name: "Rename" }));
    vi.stubGlobal("prompt", vi.fn(() => "a.jpg"));
    await userEvent.click(within(row("a.jpg")).getByRole("button", { name: "Rename" }));
    await userEvent.click(within(row("Weddings")).getByRole("button", { name: "Delete" }));
    await userEvent.click(within(row("a.jpg")).getByRole("button", { name: "Delete" }));
    expect(f.mock.calls.some(([, i]) => ["POST", "PATCH", "DELETE"].includes(i?.method ?? ""))).toBe(false);
  });

  it("renames and deletes files", async () => {
    const f = setup([file("a")]);
    render(<DashboardPage />);
    await userEvent.click(within(await screen.findByText("a.jpg").then(() => row("a.jpg"))).getByRole("button", { name: "Rename" }));
    expect(patches(f)).toContainEqual(["/transfers/a", { file_name: "New name" }]);
    await userEvent.click(within(row("a.jpg")).getByRole("button", { name: "Delete" }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("Delete a.jpg?"));
    expect(f.mock.calls.some(([u, i]) => u.endsWith("/transfers/a") && i?.method === "DELETE")).toBe(true);
  });

  it("moves files and folders with full-path labels", async () => {
    nav.params = new URLSearchParams({ folder: "f1" });
    const f = setup([file("a")], [folder("f2", "2026", "f1")]);
    render(<DashboardPage />);
    await userEvent.click(within(await screen.findByText("a.jpg").then(() => row("a.jpg"))).getByRole("button", { name: "Move" }));
    const select = await within(row("a.jpg")).findByRole("combobox");
    const labels = within(select).getAllByRole("option").map((o) => o.textContent);
    // Current folder (f1) is hidden; nested folders show their path, sorted
    expect(labels).toEqual(["Move to…", "My files (top level)", "Clients", "Weddings / 2026"]);
    await userEvent.selectOptions(select, "root");
    expect(patches(f)).toContainEqual(["/transfers/a", { folder_id: "root" }]);

    await userEvent.click(within(row("2026")).getByRole("button", { name: "Move" }));
    const fsel = await within(row("2026")).findByRole("combobox");
    expect(within(fsel).queryByRole("option", { name: "Weddings / 2026" })).toBeNull(); // itself
    await userEvent.selectOptions(fsel, "f3");
    expect(patches(f)).toContainEqual(["/folders/f2", { parent_id: "f3" }]);
  });

  it("closes the move menu on blur and hides top level at root", async () => {
    setup([file("a")]);
    render(<DashboardPage />);
    await userEvent.click(within(await screen.findByText("a.jpg").then(() => row("a.jpg"))).getByRole("button", { name: "Move" }));
    const select = await within(row("a.jpg")).findByRole("combobox");
    expect(within(select).queryByText("My files (top level)")).toBeNull();
    fireEvent.blur(select);
    expect(within(row("a.jpg")).getByRole("button", { name: "Move" })).toBeInTheDocument();
  });

  it("toggles share panels for files, folders and the current folder", async () => {
    nav.params = new URLSearchParams({ folder: "f1" });
    setup([file("a")], [folder("f2", "2026")]);
    render(<DashboardPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Share this folder" }));
    expect(await screen.findByText(/as a gallery/)).toHaveTextContent("Share “Weddings” as a gallery");
    await userEvent.click(screen.getByRole("button", { name: "Close sharing" }));
    expect(screen.queryByText(/as a gallery/)).toBeNull();

    await userEvent.click(within(row("2026")).getByRole("button", { name: "Share gallery" }));
    expect(within(row("2026")).getByText(/Shares every ready file/)).toBeInTheDocument();
    await userEvent.click(within(row("2026")).getByRole("button", { name: "Close" }));

    await userEvent.click(within(row("a.jpg")).getByRole("button", { name: "Share" }));
    expect(within(row("a.jpg")).getByRole("button", { name: "Create link" })).toBeInTheDocument();
    await userEvent.click(within(row("a.jpg")).getByRole("button", { name: "Close" }));
    expect(within(row("a.jpg")).queryByRole("button", { name: "Create link" })).toBeNull();
  });

  it("toggles forensic watermark from inside the share panel", async () => {
    const f = setup([file("a", { watermark_enabled: true })]);
    render(<DashboardPage />);
    const r = await screen.findByText("a.jpg").then(() => row("a.jpg"));
    expect(within(r).queryByRole("button", { name: /WM:/ })).toBeNull();
    await userEvent.click(within(r).getByRole("button", { name: "Share" }));
    expect(within(r).getByRole("heading", { name: "Share “a.jpg”" })).toBeInTheDocument();
    const toggle = within(r).getByRole("switch", { name: "Forensic watermark" });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await userEvent.click(toggle);
    expect(patches(f)).toContainEqual(["/transfers/a", { watermark_enabled: false }]);
  });

  it("confirms rights for a non-shareable file", async () => {
    const f = setup([file("b", { shareable: false })], [], [{ method: "POST", path: "/transfers/b/confirm-rights" }]);
    render(<DashboardPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Confirm rights" }));
    const r = within(row("b.jpg"));
    const btn = r.getByRole("button", { name: "Confirm and make shareable" });
    expect(btn).toBeDisabled();
    await userEvent.click(r.getByLabelText(/I own this image/));
    expect(btn).toBeDisabled();
    await userEvent.click(r.getAllByRole("checkbox")[1]);
    await userEvent.click(btn);
    await waitFor(() => expect(r.queryByRole("button", { name: "Confirm and make shareable" })).toBeNull());
    expect(bodyOf(f, "/transfers/b/confirm-rights")).toEqual({ rights_confirmed: true, accept_terms: true });
  });

  it("reports confirm-rights errors and can close", async () => {
    setup([file("b", { shareable: false })], [], [{ method: "POST", path: "/transfers/b/confirm-rights", status: 400, body: { detail: "nope" } }]);
    render(<DashboardPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Confirm rights" }));
    const r = within(row("b.jpg"));
    for (const c of r.getAllByRole("checkbox")) await userEvent.click(c);
    await userEvent.click(r.getByRole("button", { name: "Confirm and make shareable" }));
    expect(await screen.findByText("nope")).toBeInTheDocument();
    await userEvent.click(r.getByRole("button", { name: "Close" }));
    expect(r.queryByText(/can't be shared until/)).toBeNull();
  });

  it("shows the consent hint until both boxes are ticked", async () => {
    setup();
    render(<DashboardPage />);
    await screen.findByText("This folder is empty");
    expect(screen.getByText(/uploads are stored but can't be shared/)).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/I own the images/));
    await userEvent.click(screen.getAllByRole("checkbox")[1]);
    expect(screen.queryByText(/uploads are stored but can't be shared/)).toBeNull();
  });

  it("polls while files are processing", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const f = setup([file("a", { status: "PROCESSING" })]);
    render(<DashboardPage />);
    await screen.findByText("PROCESSING");
    const before = f.mock.calls.filter(([u]) => u.includes("/transfers")).length;
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(f.mock.calls.filter(([u]) => u.includes("/transfers")).length).toBeGreaterThan(before);
    vi.useRealTimers();
  });

  it("doesn't poll in a hidden tab, and catches up when it is shown", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    const f = setup([file("a", { status: "PROCESSING" })]);
    render(<DashboardPage />);
    await screen.findByText("PROCESSING");
    const count = () => f.mock.calls.filter(([u]) => u.includes("/transfers")).length;
    const before = count();
    await act(() => vi.advanceTimersByTimeAsync(10000));
    expect(count()).toBe(before);
    hidden.mockReturnValue(false);
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => expect(count()).toBeGreaterThan(before));
    hidden.mockRestore();
    vi.useRealTimers();
  });

  describe("upload", () => {
    type Xhr = { status: number; upload: { onprogress?: (e: unknown) => void }; onload?: () => void; onerror?: () => void; open: ReturnType<typeof vi.fn>; send: ReturnType<typeof vi.fn> };
    let xhrs: Xhr[];
    function stubXhr(behaviour: (x: Xhr) => void) {
      xhrs = [];
      vi.stubGlobal("XMLHttpRequest", vi.fn(function (this: Xhr) {
        this.status = 200;
        this.upload = {};
        this.open = vi.fn();
        this.send = vi.fn(() => setTimeout(() => behaviour(this)));
        xhrs.push(this);
      }));
    }

    const pick = (...names: string[]) =>
      userEvent.upload(document.querySelector("input[type=file]") as HTMLInputElement, names.map((n) => new File(["x"], n)));

    it("creates, uploads with progress, completes, and refreshes", async () => {
      stubXhr((x) => { x.upload.onprogress!({ lengthComputable: true, loaded: 1, total: 2 }); x.onload!(); });
      const f = setup([], [], [
        { method: "POST", path: "/transfers", body: { package_id: "p1", upload_url: "http://localhost:9000/cst-ingest/u/p1" } },
        { method: "POST", path: "/transfers/p1/complete" },
      ]);
      render(<DashboardPage />);
      await screen.findByText("This folder is empty");
      await userEvent.click(screen.getByLabelText(/I own the images/));
      await pick("one.jpg", "two.jpg");
      await waitFor(() => expect(f.mock.calls.filter(([u]) => u.endsWith("/complete"))).toHaveLength(2));
      expect(bodyOf(f, "/transfers")).toEqual({ file_name: "one.jpg", file_size_bytes: 1, folder_id: null, rights_confirmed: true, accept_terms: false });
      expect(xhrs[0].open).toHaveBeenCalledWith("PUT", "http://localhost:9000/cst-ingest/u/p1");
      await waitFor(() => expect(screen.queryByText("one.jpg")).toBeNull()); // done uploads disappear
    });

    it("shows storage and network errors, and dismisses them", async () => {
      let n = 0;
      stubXhr((x) => { if (n++ === 0) { x.status = 403; x.onload!(); } else x.onerror!(); });
      setup([], [], [{ method: "POST", path: "/transfers", body: { package_id: "p1", upload_url: "u" } }]);
      render(<DashboardPage />);
      await screen.findByText("This folder is empty");
      await pick("a.jpg", "b.jpg");
      expect(await screen.findByText("Storage rejected upload (403)")).toBeInTheDocument();
      expect(await screen.findByText("Network error during upload")).toBeInTheDocument();
      await userEvent.click(screen.getAllByRole("button", { name: "Dismiss" })[0]);
      expect(screen.queryByText("Storage rejected upload (403)")).toBeNull();
    });

    it("redirects on 401 during upload", async () => {
      setup([], [], [{ method: "POST", path: "/transfers", status: 401 }]);
      render(<DashboardPage />);
      await screen.findByText("This folder is empty");
      await pick("a.jpg");
      await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
    });

    it("uploads dropped files", async () => {
      stubXhr((x) => x.onload!());
      const f = setup([], [], [
        { method: "POST", path: "/transfers", body: { package_id: "p1", upload_url: "u" } },
        { method: "POST", path: "/transfers/p1/complete" },
      ]);
      render(<DashboardPage />);
      await screen.findByText("This folder is empty");
      fireEvent.drop(screen.getByRole("main"), { dataTransfer: { files: [new File(["x"], "drop.jpg")] } });
      await waitFor(() => expect(bodyOf(f, "/transfers")).toMatchObject({ file_name: "drop.jpg" }));
    });

    it("shows progress while uploading", async () => {
      stubXhr((x) => x.upload.onprogress!({ lengthComputable: true, loaded: 1, total: 4 }));
      setup([], [], [{ method: "POST", path: "/transfers", body: { package_id: "p1", upload_url: "u" } }]);
      render(<DashboardPage />);
      await screen.findByText("This folder is empty");
      await pick("slow.jpg");
      expect(await screen.findByText("25%")).toBeInTheDocument();
    });

    it("paginates and loads more files on button click", async () => {
      const first50 = Array.from({ length: 50 }, (_, i) => file(`item-${i}`));
      const next10 = Array.from({ length: 10 }, (_, i) => file(`next-${i}`));
      setup(first50, [], [
        { path: /^\/transfers\?.*offset=50.*$/, body: next10 },
      ]);
      render(<DashboardPage />);
      expect(await screen.findByText("item-0.jpg")).toBeInTheDocument();
      const loadMoreBtn = await screen.findByRole("button", { name: /Load more files/ });
      expect(loadMoreBtn).toBeInTheDocument();
      await userEvent.click(loadMoreBtn);
      expect(await screen.findByText("next-0.jpg")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /Load more files/ })).not.toBeInTheDocument();
    });

    it("preserves loaded pages when refreshing the folder", async () => {
      const first50 = Array.from({ length: 50 }, (_, i) => file(`item-${i}`, { status: i === 0 ? "PROCESSING" : "READY" }));
      const next10 = Array.from({ length: 10 }, (_, i) => file(`next-${i}`));
      const all60Ready = [
        file("item-0", { status: "READY" }),
        ...first50.slice(1),
        ...next10,
      ];

      const f = setup(first50, [], [
        { path: /^\/transfers\?.*offset=50.*$/, body: next10 },
        { path: /^\/transfers\?.*limit=60&offset=0.*$/, body: all60Ready },
      ]);
      render(<DashboardPage />);
      expect(await screen.findByText("item-0.jpg")).toBeInTheDocument();

      const loadMoreBtn = await screen.findByRole("button", { name: /Load more files/ });
      await userEvent.click(loadMoreBtn);
      expect(await screen.findByText("next-0.jpg")).toBeInTheDocument();

      // Trigger file rename which calls refresh()
      await userEvent.click(within(row("item-0.jpg")).getByRole("button", { name: "Rename" }));

      await waitFor(() => {
        expect(f.mock.calls.some(([u]) => u.includes("limit=60&offset=0"))).toBe(true);
      });
      // All 60 files remain visible after refresh
      expect(screen.getByText("next-0.jpg")).toBeInTheDocument();
    });

    it("advances server offset independently when overlapping files are returned", async () => {
      const first50 = Array.from({ length: 50 }, (_, i) => file(`item-${i}`));
      const overlapping50 = [
        ...first50.slice(25),
        ...Array.from({ length: 25 }, (_, i) => file(`item-${50 + i}`)),
      ];
      const page3 = [file("item-75")];

      const f = setup(first50, [], [
        { path: /^\/transfers\?.*offset=50.*$/, body: overlapping50 },
        { path: /^\/transfers\?.*offset=100.*$/, body: page3 },
      ]);
      render(<DashboardPage />);
      expect(await screen.findByText("item-0.jpg")).toBeInTheDocument();

      const loadMoreBtn = await screen.findByRole("button", { name: /Load more files/ });
      await userEvent.click(loadMoreBtn);

      expect(await screen.findByText("item-74.jpg")).toBeInTheDocument();

      const loadMoreBtn2 = await screen.findByRole("button", { name: /Load more files/ });
      await userEvent.click(loadMoreBtn2);

      await waitFor(() => {
        expect(f.mock.calls.some(([u]) => u.includes("offset=100"))).toBe(true);
      });
      expect(await screen.findByText("item-75.jpg")).toBeInTheDocument();
    });

    it("rejects an older refresh that completes after loadMore has appended files", async () => {
      const first50 = Array.from({ length: 50 }, (_, i) => file(`item-${i}`));
      const next10 = Array.from({ length: 10 }, (_, i) => file(`next-${i}`));

      let resolveSlowRefresh!: (value: unknown) => void;
      const slowRefreshPromise = new Promise((resolve) => {
        resolveSlowRefresh = resolve;
      });

      let refreshTriggered = false;
      const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input).replace("http://api.test", "");
        if (init?.method === "PATCH") return json({});
        if (path === "/auth/me") return json({ email: "me@x.com" });
        if (path.startsWith("/folders")) return json([]);
        if (path.includes("offset=50")) return json(next10);
        if (path === "/transfers") {
          if (refreshTriggered) {
            await slowRefreshPromise;
            return json(first50);
          }
          return json(first50);
        }
        return json({ detail: "not found" }, 404);
      });
      vi.stubGlobal("fetch", fn);

      render(<DashboardPage />);
      expect(await screen.findByText("item-0.jpg")).toBeInTheDocument();

      // Trigger slow refresh in background via rename action
      refreshTriggered = true;
      await userEvent.click(within(row("item-0.jpg")).getByRole("button", { name: "Rename" }));
      await waitFor(() =>
        expect(fn.mock.calls.filter(([u]) => String(u).endsWith("/transfers")).length).toBeGreaterThan(1),
      );

      // Start loadMore while the slow refresh is pending
      const loadMoreBtn = await screen.findByRole("button", { name: /Load more files/ });
      await userEvent.click(loadMoreBtn);
      expect(await screen.findByText("next-0.jpg")).toBeInTheDocument();

      // Now resolve the older slow refresh (which only had 50 items)
      await act(async () => {
        resolveSlowRefresh(first50);
      });

      // The 10 newly loaded files must still be displayed because the stale refresh was rejected
      expect(screen.getByText("next-0.jpg")).toBeInTheDocument();
    });

    it("resets loadingMore on folder change and ignores late cleanup from prior folder", async () => {
      const first50 = Array.from({ length: 50 }, (_, i) => file(`item-${i}`));
      let resolveSlowLoadMore!: (value: unknown) => void;
      const slowLoadMorePromise = new Promise((resolve) => {
        resolveSlowLoadMore = resolve;
      });

      const fn = vi.fn(async (input: RequestInfo | URL) => {
        const path = String(input).replace("http://api.test", "");
        if (path === "/auth/me") return json({ email: "me@x.com" });
        if (path.startsWith("/folders")) return json([folder("f1", "Weddings")]);
        if (path.includes("offset=50")) {
          await slowLoadMorePromise;
          return json([]);
        }
        return json(first50);
      });
      vi.stubGlobal("fetch", fn);

      const { rerender } = render(<DashboardPage />);
      expect(await screen.findByText("item-0.jpg")).toBeInTheDocument();

      const loadMoreBtn = await screen.findByRole("button", { name: /Load more files/ });
      await userEvent.click(loadMoreBtn);
      expect(screen.getByText("Loading more files…")).toBeInTheDocument();

      // User navigates into folder f1 while loadMore was pending
      nav.params = new URLSearchParams({ folder: "f1" });
      rerender(<DashboardPage />);

      // In the new folder, loadingMore should be reset so button is not stuck in disabled state
      await waitFor(() => {
        const btn = screen.queryByRole("button", { name: /Load more files/ });
        if (btn) {
          expect(btn).not.toBeDisabled();
        }
      });

      // Late resolution from previous folder finishes
      await act(async () => {
        resolveSlowLoadMore([]);
      });

      // Verify button in new folder remains ready and functional
      const newFolderBtn = await screen.findByRole("button", { name: /Load more files/ });
      expect(newFolderBtn).not.toBeDisabled();
    });
  });
});
