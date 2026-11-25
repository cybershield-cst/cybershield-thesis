import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import RecoveryCodes from "@/components/RecoveryCodes";
import SiteFooter from "@/components/SiteFooter";
import SiteNav from "@/components/SiteNav";
import { announceDisplayName } from "@/lib/api";
import { mockFetch } from "../../helpers";
import { nav } from "../../setup";

describe("SiteFooter", () => {
  it("renders platform links and the current year", () => {
    render(<SiteFooter />);
    for (const [name, href] of [["Sign in", "/login"], ["Register", "/register"], ["Terms of Service", "/terms"]]) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
    }
    expect(screen.getByText(new RegExp(`© ${new Date().getFullYear()}`))).toBeInTheDocument();
    expect(screen.getByText(/Development build/i)).toBeInTheDocument();
  });
});

describe("SiteNav", () => {
  it("renders shell while the session check is pending and leaves nav empty", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    const { container } = render(<SiteNav />);
    expect(container.querySelector("nav")).toBeEmptyDOMElement();
    // One responsive sidebar (tab bar on phones, rail on tablets): a single brand link
    expect(screen.getAllByRole("link", { name: "CyberShield" })).toHaveLength(1);
    expect(screen.queryByRole("link", { name: "Sign in" })).toBeNull();
    expect(screen.queryByRole("link", { name: "My files" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("shows public links when signed out", async () => {
    mockFetch([{ path: "/auth/me", status: 401 }]);
    render(<SiteNav />);
    expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Register" })).toHaveAttribute("href", "/register");
  });

  it("shows app links when signed in and signs out", async () => {
    const f = mockFetch([{ path: "/auth/me", body: { email: "a@b.c" } }, { method: "POST", path: "/auth/logout" }]);
    render(<SiteNav />);
    for (const n of ["My files", "Trace", "Reports", "Profile", "Account"]) expect(await screen.findByRole("link", { name: n })).toBeInTheDocument();
    // The sidebar footer shows who is signed in
    expect(screen.getByText("a@b.c")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(f).toHaveBeenCalledWith("http://api.test/auth/logout", expect.objectContaining({ method: "POST" }));
    expect(nav.push).toHaveBeenCalledWith("/login");
    expect(screen.getByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });

  it("shows the display name from /auth/me and follows account renames", async () => {
    mockFetch([{ path: "/auth/me", body: { user_id: "u1", email: "a@b.c", display_name: "Ana Lee" } }]);
    render(<SiteNav />);
    expect(await screen.findByText("Ana Lee")).toBeInTheDocument();
    act(() => announceDisplayName("Ana L."));
    expect(await screen.findByText("Ana L.")).toBeInTheDocument();
    act(() => announceDisplayName(null));
    expect(await screen.findByText("a")).toBeInTheDocument();
  });

  it("still signs out locally if logout fails", async () => {
    mockFetch([{ path: "/auth/me" }, { method: "POST", path: "/auth/logout", status: 500 }]);
    render(<SiteNav />);
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(nav.push).toHaveBeenCalledWith("/login");
  });

  it("re-checks the session on navigation", async () => {
    const f = mockFetch([{ path: "/auth/me" }]);
    const { rerender } = render(<SiteNav />);
    await screen.findByText("My files");
    nav.pathname = "/other";
    rerender(<SiteNav />);
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2));
  });

  it("marks active sidebar link with aria-current='page' only for exact match", async () => {
    mockFetch([{ path: "/auth/me", body: { email: "a@b.c", is_admin: true } }]);
    nav.pathname = "/admin/users";
    render(<SiteNav />);
    const adminLink = await screen.findByRole("link", { name: "Control center" });
    expect(adminLink).toHaveClass("active-link");
    expect(adminLink).not.toHaveAttribute("aria-current");

    const inactiveLink = screen.getByRole("link", { name: "Trace" });
    expect(inactiveLink).not.toHaveAttribute("aria-current");
    expect(inactiveLink).not.toHaveClass("active-link");
  });

  it("sets aria-current='page' on exact match", async () => {
    mockFetch([{ path: "/auth/me", body: { email: "a@b.c" } }]);
    nav.pathname = "/dashboard";
    render(<SiteNav />);
    const activeLink = await screen.findByRole("link", { name: "My files" });
    expect(activeLink).toHaveAttribute("aria-current", "page");
  });

  it("highlights the section for nested app routes, not only admin", async () => {
    mockFetch([{ path: "/auth/me", body: { email: "a@b.c" } }]);
    nav.pathname = "/reports/42";
    render(<SiteNav />);
    const reports = await screen.findByRole("link", { name: "Reports" });
    expect(reports).toHaveClass("active-link");
    expect(reports).not.toHaveAttribute("aria-current");
  });

  it("keeps the admin section out of the nav for non-admins", async () => {
    mockFetch([{ path: "/auth/me", body: { email: "a@b.c", is_admin: false } }]);
    render(<SiteNav />);
    await screen.findByRole("link", { name: "My files" });
    expect(screen.queryByRole("link", { name: "Control center" })).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Admin" })).toBeNull();
  });
});

describe("RecoveryCodes", () => {
  const codes = ["AAAAA-11111", "BBBBB-22222"];

  it("lists codes and the recovery key", () => {
    render(<RecoveryCodes codes={codes} recoveryKey="KEY-123" email="a@b.c" />);
    expect(screen.getByText("KEY-123")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("omits the key block without a key", () => {
    render(<RecoveryCodes codes={codes} />);
    expect(screen.queryByText(/Recovery key:/)).toBeNull();
  });

  it("copies the full text and resets the label after 2s", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const writeText = vi.fn(async (_t: string) => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<RecoveryCodes codes={codes} recoveryKey="KEY-123" email="a@b.c" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
    const text = writeText.mock.calls[0][0] as string;
    expect(text).toContain("for a@b.c");
    expect(text).toContain("KEY-123");
    expect(text).toContain("AAAAA-11111\nBBBBB-22222");
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("downloads a .txt", async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<RecoveryCodes codes={codes} />);
    await userEvent.click(screen.getByRole("button", { name: "Download .txt" }));
    expect(click).toHaveBeenCalled();
  });
});


