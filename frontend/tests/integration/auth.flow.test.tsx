import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import AccountPage from "@/app/account/page";
import DashboardPage from "@/app/dashboard/page";
import LoginPage from "@/app/login/page";
import RegisterPage from "@/app/register/page";
import ResetPasswordPage from "@/app/reset-password/page";
import SiteNav from "@/components/SiteNav";
import { totpAt } from "@/lib/totp";
import { nav } from "../setup";
import { db, seedUser, TOTP, useFakeApi } from "./fakeApi";

useFakeApi();

const type = (label: string | RegExp, v: string) => userEvent.type(screen.getByLabelText(label), v);

/** Password step only (for cases where it should be rejected). */
async function enterPassword(email: string, password: string) {
  render(<LoginPage />);
  await type("Email", email);
  await type("Password", password);
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
}

async function signIn(email: string, password: string, code = TOTP) {
  await enterPassword(email, password);
  await userEvent.type(await screen.findByLabelText(/6-digit code/), code);
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("Account lifecycle", () => {
  it("register â†’ save recovery codes â†’ sign in with 2FA â†’ see my files â†’ sign out", async () => {
    const u = userEvent.setup();

    // 1. Register
    const reg = render(<RegisterPage />);
    await type("Email", "new@studio.com");
    await type(/^Password/, "long enough password");
    await type("Confirm password", "long enough password");
    await u.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
    expect(screen.getByText("KEY-ONE-TWO")).toBeInTheDocument();
    await u.click(screen.getByRole("checkbox"));
    await u.type(screen.getByLabelText(/6-digit code/), await totpAt("JBSWY3DPEHPK3PXP", Math.floor(Date.now() / 30_000)));
    await u.click(screen.getByRole("button", { name: "Check code" }));
    expect(await screen.findByRole("link", { name: /Continue to sign in/ })).toHaveAttribute("href", "/login");
    reg.unmount();

    // 2. Sign in with password + authenticator code
    await signIn("new@studio.com", "long enough password");
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/dashboard"));
    expect(db.session).toBe("new@studio.com");
    cleanup();

    // 3. The dashboard knows who I am and the header shows app links
    render(<><SiteNav /><DashboardPage /></>);
    expect(await screen.findByText("new@studio.com")).toBeInTheDocument();
    expect(await screen.findByText("This folder is empty")).toBeInTheDocument();

    // 4. Sign out ends the session on the server
    await u.click(await screen.findByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(db.session).toBeNull());
    expect(nav.push).toHaveBeenCalledWith("/login");
  });

  it("cannot register the same email twice", async () => {
    seedUser("taken@studio.com", "whatever password", false);
    render(<RegisterPage />);
    await type("Email", "taken@studio.com");
    await type(/^Password/, "long enough password");
    await type("Confirm password", "long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("An account with this email already exists")).toBeInTheDocument();
  });

  it("wrong password and wrong 2FA code keep the user out", async () => {
    seedUser("ana@studio.com", "correct horse battery", false);
    render(<LoginPage />);
    await type("Email", "ana@studio.com");
    await type("Password", "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Wrong email or password")).toBeInTheDocument();

    await userEvent.clear(screen.getByLabelText("Password"));
    await type("Password", "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await type(/6-digit code/, "000000");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Invalid code")).toBeInTheDocument();
    expect(db.session).toBeNull();
    expect(nav.push).not.toHaveBeenCalled();
  });

  it("a recovery code signs in once and cannot be reused", async () => {
    seedUser("ana@studio.com", "correct horse battery", false);
    const recover = async () => {
      render(<LoginPage />);
      await type("Email", "ana@studio.com");
      await type("Password", "correct horse battery");
      await userEvent.click(screen.getByRole("button", { name: "Continue" }));
      await userEvent.click(await screen.findByRole("button", { name: /Use a recovery code/ }));
      await type("Recovery code", "aaaaa-11111");
      await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    };
    await recover();
    await waitFor(() => expect(db.session).toBe("ana@studio.com"));
    cleanup();

    db.session = null;
    await recover();
    expect(await screen.findByText("Invalid recovery code")).toBeInTheDocument();
    expect(db.session).toBeNull();
  });

  it("forgotten password: reset with recovery key, old password stops working", async () => {
    seedUser("ana@studio.com", "old password 123", false);
    render(<ResetPasswordPage />);
    await type("Email", "ana@studio.com");
    await type("Recovery key", "key-one-two");
    await type(/6-digit code/, TOTP);
    await type("New password (12+ characters)", "brand new password");
    await type("Confirm new password", "brand new password");
    await userEvent.click(screen.getByRole("button", { name: "Reset password" }));
    expect(await screen.findByText(/Your password has been changed/)).toBeInTheDocument();
    cleanup();

    await enterPassword("ana@studio.com", "old password 123");
    expect(await screen.findByText("Wrong email or password")).toBeInTheDocument();
    cleanup();

    await signIn("ana@studio.com", "brand new password");
    await waitFor(() => expect(db.session).toBe("ana@studio.com"));
  });

  it("change password in Account, then sign in with the new one", async () => {
    seedUser("ana@studio.com", "old password 123");
    render(<AccountPage />);
    await userEvent.type(await screen.findByLabelText("Current password"), "old password 123");
    await type(/^New password/, "new password 456");
    await type("Confirm new password", "new password 456");
    await userEvent.type(screen.getAllByLabelText("Authenticator code")[0], TOTP);
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText(/Password changed\. Signed out 1 other session/)).toBeInTheDocument();
    cleanup();

    db.session = null;
    await signIn("ana@studio.com", "new password 456");
    await waitFor(() => expect(db.session).toBe("ana@studio.com"));
  });

  it("delete account erases it: signing in afterwards fails", async () => {
    seedUser("ana@studio.com", "correct horse battery");
    render(<AccountPage />);
    await userEvent.click(await screen.findByLabelText(/permanently erased/));
    await userEvent.type(screen.getByPlaceholderText("DELETE"), "DELETE");
    await type("Password", "correct horse battery");
    await userEvent.type(screen.getAllByLabelText("Authenticator code")[1], TOTP);
    await userEvent.click(screen.getByRole("button", { name: "Delete account" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/"));
    expect(db.users.has("ana@studio.com")).toBe(false);
    cleanup();

    await enterPassword("ana@studio.com", "correct horse battery");
    expect(await screen.findByText("Wrong email or password")).toBeInTheDocument();
  });

  it("an ended session sends the private pages back to sign in", async () => {
    seedUser("ana@studio.com", "correct horse battery", false);
    for (const Page of [DashboardPage, AccountPage]) {
      render(<Page />);
      await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/login"));
      cleanup();
      nav.push.mockClear();
    }
  });
});
