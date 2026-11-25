import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AccountPage from "@/app/account/page";
import ReportsPage from "@/app/reports/page";
import SettingsPage from "@/app/settings/page";
import TracePage from "@/app/trace/page";
import { found } from "../../fixtures";
import { bodyOf, mockFetch } from "../../helpers";
import { nav } from "../../setup";

const profile = {
  creator_name: "Ana", copyright_notice: null, website: null, ai_training: "allowed", ai_generative_training: "notAllowed",
  ai_inference: "allowed", data_mining: "allowed", ai_policy_url: null, report_recipient: "masked",
  report_show_file_name: true, report_show_analyst: false,
};

beforeEach(() => { vi.stubGlobal("confirm", vi.fn(() => true)); });

describe("TracePage", () => {
  it("redirects to login on 401", async () => {
    mockFetch([{ path: "/auth/profile", status: 401 }]);
    render(<TracePage />);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
  });

  it("shows other load errors", async () => {
    mockFetch([{ path: "/auth/profile", status: 500, body: { detail: "boom" } }]);
    render(<TracePage />);
    expect(await screen.findByText("boom")).toBeInTheDocument();
  });

  it("loads privacy settings (with defaults) and renders the panel", async () => {
    mockFetch([{ path: "/auth/profile", body: { report_recipient: "full" } }]);
    render(<TracePage />);
    expect(await screen.findByText("Trace a leaked image")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Trace" })).toBeInTheDocument();
  });
});

describe("ReportsPage", () => {
  const saved = {
    report_id: "r1", title: "Leak A", file_name: "a.jpg", sha256: "h", found: true, recipient_email: "c@x.com",
    analysed_at: "2026-01-01T00:00:00Z", saved_at: "2026-01-02T00:00:00Z",
  };

  it("shows an empty state", async () => {
    mockFetch([{ path: "/forensics/reports", body: [] }, { path: "/auth/profile", body: profile }]);
    render(<ReportsPage />);
    expect(await screen.findByText("No saved reports yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Trace an image/ })).toHaveAttribute("href", "/trace");
  });

  it("lists reports and redirects on 401", async () => {
    mockFetch([{ path: "/forensics/reports", status: 401 }, { path: "/auth/profile", status: 401 }]);
    render(<ReportsPage />);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
  });

  it("lists, opens, and deletes a report", async () => {
    const f = mockFetch([
      { path: "/forensics/reports", body: [saved, { ...saved, report_id: "r2", title: null, file_name: null, found: false, recipient_email: null }] },
      { path: "/auth/profile", body: profile },
      { path: "/forensics/reports/r1", body: { ...saved, result: found } },
      { method: "DELETE", path: "/forensics/reports/r1" },
    ]);
    render(<ReportsPage />);
    expect(await screen.findByText("Leak A")).toBeInTheDocument();
    expect(screen.getByText("a.jpg")).toBeInTheDocument();
    expect(screen.getByText("Untitled report")).toBeInTheDocument();
    expect(screen.getByText("No match")).toBeInTheDocument();

    await userEvent.click(screen.getAllByRole("button", { name: "Open" })[0]);
    expect(await screen.findByRole("heading", { level: 1, name: "Leak A" })).toBeInTheDocument();
    expect(window.scrollTo).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Delete report" }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('"Leak A"'));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "My reports" })).toBeInTheDocument());
    expect(f.mock.calls.some(([u, i]) => u.endsWith("/forensics/reports/r1") && i?.method === "DELETE")).toBe(true);
  });

  it("labels vault-original matches instead of showing them as leaks", async () => {
    mockFetch([
      {
        path: "/forensics/reports",
        body: [
          { ...saved, report_id: "v1", title: "Vault new", recipient_email: null },
          { ...saved, report_id: "v2", title: "Vault old", recipient_email: "None (unwatermarked vault original)" },
        ],
      },
      { path: "/auth/profile", body: profile },
    ]);
    render(<ReportsPage />);
    expect(await screen.findByText("Vault new")).toBeInTheDocument();
    expect(screen.getAllByText("Vault match")).toHaveLength(2);
    expect(screen.getAllByText("Vault original")).toHaveLength(2);
    expect(screen.queryByText("Match")).toBeNull();
    expect(screen.queryByText(/None \(unwatermarked/)).toBeNull();
  });

  it("goes back to the list", async () => {
    mockFetch([
      { path: "/forensics/reports", body: [saved] }, { path: "/auth/profile", body: profile },
      { path: "/forensics/reports/r1", body: { ...saved, result: found } },
    ]);
    render(<ReportsPage />);
    await userEvent.click(await screen.findByText("Leak A"));
    await userEvent.click(await screen.findByRole("button", { name: "← All reports" }));
    expect(screen.getByRole("heading", { level: 1, name: "My reports" })).toBeInTheDocument();
  });

  it("does not delete when cancelled and shows open errors", async () => {
    vi.stubGlobal("confirm", vi.fn(() => false));
    const f = mockFetch([
      { path: "/forensics/reports", body: [saved] }, { path: "/auth/profile", body: profile },
      { path: "/forensics/reports/r1", status: 500, body: { detail: "decrypt failed" } },
    ]);
    render(<ReportsPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(f.mock.calls.some(([, i]) => i?.method === "DELETE")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByText("decrypt failed")).toBeInTheDocument();
  });

  it("shows delete errors", async () => {
    mockFetch([
      { path: "/forensics/reports", body: [saved] }, { path: "/auth/profile", body: profile },
      { method: "DELETE", path: "/forensics/reports/r1", status: 500, body: { detail: "cannot delete" } },
    ]);
    render(<ReportsPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText("cannot delete")).toBeInTheDocument();
  });
});

describe("SettingsPage", () => {
  it("redirects on 401 and shows other errors", async () => {
    mockFetch([{ path: "/auth/profile", status: 401 }]);
    const { unmount } = render(<SettingsPage />);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
    unmount();
    mockFetch([{ path: "/auth/profile", status: 500, body: { detail: "boom" } }]);
    render(<SettingsPage />);
    expect(await screen.findByText("boom")).toBeInTheDocument();
  });

  it("edits and saves the profile", async () => {
    const f = mockFetch([
      { path: "/auth/profile", body: profile },
      { method: "PUT", path: "/auth/profile", body: { ...profile, creator_name: "Ana Studio" } },
    ]);
    render(<SettingsPage />);
    expect(await screen.findByText("1 of 4 reserved")).toBeInTheDocument();
    expect(screen.getByText("c***@example.com")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/Name or organisation/), " Studio");
    await userEvent.type(screen.getByLabelText("Website"), "https://a.com");
    await userEvent.type(screen.getByLabelText("Copyright notice"), "© Ana");
    await userEvent.type(screen.getByLabelText(/AI licensing page/), "https://a.com/ai");
    for (const g of ["Other AI / ML training", "AI inference", "Other data mining"]) {
      await userEvent.click(screen.getAllByRole("radiogroup", { name: g })[0].querySelector("button")!);
    }
    expect(screen.getByText("All reserved")).toBeInTheDocument();
    const rg = screen.getByRole("radiogroup", { name: "Recipient's email" });
    await userEvent.click(rg.querySelector("button")!); // Full
    expect(screen.getByText("client@example.com")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Hidden" }));
    expect(screen.getByText("(not shown)")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Include the original file name"));
    await userEvent.click(screen.getByLabelText(/Include my account email/));

    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    expect(await screen.findByText(/Saved\. New downloads/)).toBeInTheDocument();
    expect(bodyOf(f, "/auth/profile", "PUT")).toEqual({
      ...profile, creator_name: "Ana Studio", website: "https://a.com", copyright_notice: "© Ana", ai_policy_url: "https://a.com/ai",
      ai_training: "notAllowed", ai_inference: "notAllowed", data_mining: "notAllowed",
      report_recipient: "hidden", report_show_file_name: false, report_show_analyst: true,
    });
    // Editing again clears the saved note
    await userEvent.type(screen.getByLabelText("Website"), "x");
    expect(screen.queryByText(/Saved\. New downloads/)).toBeNull();
  });

  it("shows 'All allowed' and save errors", async () => {
    mockFetch([
      { path: "/auth/profile", body: { ...profile, ai_generative_training: "allowed" } },
      { method: "PUT", path: "/auth/profile", status: 422, body: { detail: [{ msg: "bad url" }] } },
    ]);
    render(<SettingsPage />);
    expect(await screen.findByText("All allowed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    expect(await screen.findByText("bad url")).toBeInTheDocument();
  });
});

describe("AccountPage", () => {
  const acct = { email: "a@b.c", display_name: "Ana", created_at: "2025-01-01T00:00:00Z", deactivated_at: null };

  it("redirects on 401 and shows other load errors", async () => {
    mockFetch([{ path: "/account", status: 401, body: { detail: "Not signed in" } }]);
    const { unmount } = render(<AccountPage />);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
    unmount();
    mockFetch([{ path: "/account", status: 500, body: { detail: "boom" } }]);
    render(<AccountPage />);
    expect(await screen.findByText("boom")).toBeInTheDocument();
  });

  it("saves the display name", async () => {
    const f = mockFetch([{ path: "/account", body: acct }, { method: "PATCH", path: "/account", body: { ...acct, display_name: "Bo" } }]);
    render(<AccountPage />);
    const input = await screen.findByPlaceholderText("Your name");
    expect(input).toHaveValue("Ana");
    await userEvent.clear(input);
    await userEvent.type(input, "Bo");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(bodyOf(f, "/account", "PATCH")).toEqual({ display_name: "Bo" });
  });

  async function fillPassword(confirm = "newpassword12") {
    await userEvent.type(screen.getByLabelText("Current password"), "old");
    await userEvent.type(screen.getByLabelText(/^New password/), "newpassword12");
    await userEvent.type(screen.getByLabelText("Confirm new password"), confirm);
    await userEvent.type(screen.getAllByLabelText("Authenticator code")[0], "123456");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  }

  it("changes the password", async () => {
    const f = mockFetch([{ path: "/account", body: acct }, { method: "POST", path: "/account/password", body: { other_sessions_ended: 2 } }]);
    render(<AccountPage />);
    await screen.findByText("Account settings");
    await fillPassword();
    expect(await screen.findByText("Password changed. Signed out 2 other session(s).")).toBeInTheDocument();
    expect(bodyOf(f, "/account/password")).toEqual({ current_password: "old", new_password: "newpassword12", code: "123456" });
    expect(screen.getByLabelText("Current password")).toHaveValue("");
  });

  it("reports mismatched and wrong passwords without redirecting", async () => {
    mockFetch([{ path: "/account", body: acct }, { method: "POST", path: "/account/password", status: 401, body: { detail: "Wrong password" } }]);
    render(<AccountPage />);
    await screen.findByText("Account settings");
    await fillPassword("mismatch12345");
    expect(await screen.findByText("New passwords don't match")).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Confirm new password"));
    await userEvent.type(screen.getByLabelText("Confirm new password"), "newpassword12");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Wrong password")).toBeInTheDocument();
    expect(nav.push).not.toHaveBeenCalled();
  });

  it("exports data", async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    mockFetch([{ path: "/account", body: acct }, { path: "/account/export", body: { a: 1 } }]);
    render(<AccountPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Download your data" }));
    expect(await screen.findByText("Downloaded.")).toBeInTheDocument();
    expect(click).toHaveBeenCalled();
  });

  it("redirects to login when export hits 401", async () => {
    mockFetch([{ path: "/account", body: acct }, { path: "/account/export", status: 401, body: { detail: "Session ended" } }]);
    render(<AccountPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Download your data" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
    expect(screen.queryByText("Downloaded.")).toBeNull();
  });

  it("shows non-401 export errors in the export section", async () => {
    mockFetch([{ path: "/account", body: acct }, { path: "/account/export", status: 500, body: { detail: "export failed" } }]);
    render(<AccountPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Download your data" }));
    expect(await screen.findByText("export failed")).toBeInTheDocument();
    expect(screen.queryByText("Downloaded.")).toBeNull();
    expect(nav.push).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Download your data" })).toBeEnabled();
  });

  it("deactivates and reactivates", async () => {
    const deactivated = { ...acct, deactivated_at: "2026-01-01T00:00:00Z" };
    const f = mockFetch([
      { path: "/account", body: acct },
      { method: "POST", path: "/account/deactivate", body: deactivated },
      { method: "POST", path: "/account/reactivate", body: acct },
    ]);
    render(<AccountPage />);
    await userEvent.type(await screen.findByPlaceholderText("Your password"), "pw");
    await userEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText("Your account is deactivated")).toBeInTheDocument();
    expect(bodyOf(f, "/account/deactivate")).toEqual({ password: "pw" });
    await userEvent.click(screen.getByRole("button", { name: "Reactivate" }));
    expect(await screen.findByText("Reactivated.")).toBeInTheDocument();
    expect(screen.queryByText("Your account is deactivated")).toBeNull();
  });

  it("requires checkbox + DELETE before deleting, then leaves", async () => {
    const f = mockFetch([{ path: "/account", body: acct }, { method: "POST", path: "/account/delete" }]);
    render(<AccountPage />);
    const btn = await screen.findByRole("button", { name: "Delete account" });
    expect(btn).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/permanently erased/));
    await userEvent.type(screen.getByPlaceholderText("DELETE"), "delete");
    expect(btn).toBeDisabled();
    await userEvent.clear(screen.getByPlaceholderText("DELETE"));
    await userEvent.type(screen.getByPlaceholderText("DELETE"), "DELETE");
    expect(btn).toBeEnabled();
    await userEvent.type(screen.getByLabelText("Password"), "pw");
    await userEvent.type(screen.getAllByLabelText("Authenticator code")[1], "654321");
    await userEvent.click(btn);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/"));
    expect(nav.refresh).toHaveBeenCalled();
    expect(bodyOf(f, "/account/delete")).toEqual({ password: "pw", code: "654321", confirm_erasure: true, confirm_text: "DELETE" });
  });

  it("shows delete errors", async () => {
    mockFetch([{ path: "/account", body: acct }, { method: "POST", path: "/account/delete", status: 400, body: { detail: "Wrong code" } }]);
    render(<AccountPage />);
    await userEvent.click(await screen.findByLabelText(/permanently erased/));
    await userEvent.type(screen.getByPlaceholderText("DELETE"), "DELETE");
    await userEvent.type(screen.getByLabelText("Password"), "pw");
    await userEvent.type(screen.getAllByLabelText("Authenticator code")[1], "654321");
    await userEvent.click(screen.getByRole("button", { name: "Delete account" }));
    expect(await screen.findByText("Wrong code")).toBeInTheDocument();
    expect(nav.push).not.toHaveBeenCalled();
  });
});
