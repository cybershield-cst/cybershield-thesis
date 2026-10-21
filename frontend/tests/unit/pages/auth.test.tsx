import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import LoginPage from "@/app/login/page";
import RegisterPage from "@/app/register/page";
import ResetPasswordPage from "@/app/reset-password/page";
import { bodyOf, mockFetch } from "../../helpers";
import { nav } from "../../setup";

const type = (label: string | RegExp, v: string) => userEvent.type(screen.getByLabelText(label), v);

describe("LoginPage", () => {
  async function passwordStep() {
    await type("Email", "a@b.c");
    await type("Password", "secretpassword");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await screen.findByText("Step 2 of 2");
  }

  it("signs in with password then TOTP", async () => {
    const f = mockFetch([
      { method: "POST", path: "/auth/login", body: { mfa_token: "mt" } },
      { method: "POST", path: "/auth/mfa/verify" },
    ]);
    render(<LoginPage />);
    expect(screen.getByText("Step 1 of 2")).toBeInTheDocument();
    await passwordStep();
    expect(bodyOf(f, "/auth/login")).toEqual({ email: "a@b.c", password: "secretpassword" });
    // Code field starts empty and strips non-digits
    const code = screen.getByLabelText(/6-digit code/);
    expect(code).toHaveValue("");
    await userEvent.type(code, "12a34 5678");
    expect(code).toHaveValue("123456");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/dashboard"));
    expect(bodyOf(f, "/auth/mfa/verify")).toEqual({ mfa_token: "mt", code: "123456" });
  });

  it("signs in with an uppercased recovery code", async () => {
    const f = mockFetch([
      { method: "POST", path: "/auth/login", body: { mfa_token: "mt" } },
      { method: "POST", path: "/auth/mfa/verify" },
    ]);
    render(<LoginPage />);
    await passwordStep();
    await userEvent.click(screen.getByRole("button", { name: /Use a recovery code/ }));
    await type("Recovery code", "abcde-12345");
    expect(screen.getByLabelText("Recovery code")).toHaveValue("ABCDE-12345");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(bodyOf(f, "/auth/mfa/verify")).toEqual({ mfa_token: "mt", recovery_code: "ABCDE-12345" }));
    await userEvent.click(screen.getByRole("button", { name: "Use authenticator code instead" }));
    expect(screen.getByLabelText(/6-digit code/)).toBeInTheDocument();
  });

  it("shows errors and can go back", async () => {
    mockFetch([
      { method: "POST", path: "/auth/login", body: { mfa_token: "mt" } },
      { method: "POST", path: "/auth/mfa/verify", status: 401, body: { detail: "Invalid code" } },
    ]);
    render(<LoginPage />);
    await passwordStep();
    await type(/6-digit code/, "000000");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Invalid code")).toBeInTheDocument();
    expect(nav.push).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it("shows a bad password error", async () => {
    mockFetch([{ method: "POST", path: "/auth/login", status: 401, body: { detail: "Wrong email or password" } }]);
    render(<LoginPage />);
    await type("Email", "a@b.c");
    await type("Password", "x");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Wrong email or password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeEnabled();
  });

  it("links to reset and register", () => {
    render(<LoginPage />);
    expect(screen.getByRole("link", { name: "Forgot password?" })).toHaveAttribute("href", "/reset-password");
    expect(screen.getByRole("link", { name: "Create one" })).toHaveAttribute("href", "/register");
  });
});

describe("RegisterPage", () => {
  async function fill(confirm = "longpassword1") {
    await type("Email", "a@b.c");
    await type(/^Password/, "longpassword1");
    await type("Confirm password", confirm);
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
  }

  it("rejects mismatched passwords without calling the API", async () => {
    const f = mockFetch([]);
    render(<RegisterPage />);
    await fill("different12345");
    expect(screen.getByText("Passwords do not match")).toBeInTheDocument();
    expect(f).not.toHaveBeenCalled();
  });

  it("shows API errors", async () => {
    mockFetch([{ method: "POST", path: "/auth/register", status: 409, body: { detail: "Email taken" } }]);
    render(<RegisterPage />);
    await fill();
    expect(await screen.findByText("Email taken")).toBeInTheDocument();
  });

  it("shows QR, secret and recovery codes, gated by the saved checkbox", async () => {
    const f = mockFetch([{
      method: "POST", path: "/auth/register",
      body: { otpauth_uri: "otpauth://totp/CS:a@b.c?secret=SECRET123&issuer=CS", recovery_codes: ["C1", "C2"], recovery_key: "RK" },
    }]);
    render(<RegisterPage />);
    await fill();
    expect(await screen.findByAltText("Authenticator QR code")).toHaveAttribute("src", "data:image/png;base64,QR");
    expect(bodyOf(f, "/auth/register")).toEqual({ email: "a@b.c", password: "longpassword1" });
    expect(screen.getByText("SECRET123")).toBeInTheDocument();
    expect(screen.getByText("RK")).toBeInTheDocument();
    expect(screen.getByText("C1")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Continue to sign in/ })).toBeNull();
    await userEvent.click(screen.getByRole("checkbox"));
    expect(screen.getByRole("link", { name: /Continue to sign in/ })).toHaveAttribute("href", "/login");
  });
});

describe("ResetPasswordPage", () => {
  async function fill(confirm = "newpassword12") {
    await type("Email", "a@b.c");
    await type("Recovery key", "abc-def");
    await type("New password (12+ characters)", "newpassword12");
    await type("Confirm new password", confirm);
  }

  it("rejects mismatched passwords", async () => {
    const f = mockFetch([]);
    render(<ResetPasswordPage />);
    await fill("otherpassword1");
    await type(/6-digit code/, "123456");
    await userEvent.click(screen.getByRole("button", { name: "Reset password" }));
    expect(screen.getByText("New passwords don't match")).toBeInTheDocument();
    expect(f).not.toHaveBeenCalled();
  });

  it("resets with key + TOTP", async () => {
    const f = mockFetch([{ method: "POST", path: "/auth/password-reset" }]);
    render(<ResetPasswordPage />);
    await fill();
    expect(screen.getByLabelText("Recovery key")).toHaveValue("ABC-DEF");
    await type(/6-digit code/, "12x3456");
    await userEvent.click(screen.getByRole("button", { name: "Reset password" }));
    expect(await screen.findByText(/Your password has been changed/)).toBeInTheDocument();
    expect(bodyOf(f, "/auth/password-reset")).toEqual({ email: "a@b.c", recovery_key: "ABC-DEF", new_password: "newpassword12", code: "123456" });
  });

  it("resets with key + recovery code", async () => {
    const f = mockFetch([{ method: "POST", path: "/auth/password-reset" }]);
    render(<ResetPasswordPage />);
    await userEvent.click(screen.getByRole("button", { name: /Use a recovery code/ }));
    await fill();
    await type("Recovery code", "xyz-1");
    expect(screen.getByLabelText("Recovery code")).toHaveValue("XYZ-1");
    await userEvent.click(screen.getByRole("button", { name: "Reset password" }));
    await screen.findByText(/Your password has been changed/);
    expect(bodyOf(f, "/auth/password-reset")).toMatchObject({ recovery_code: "XYZ-1" });
    expect(bodyOf(f, "/auth/password-reset").code).toBeUndefined();
  });

  it("shows API errors", async () => {
    mockFetch([{ method: "POST", path: "/auth/password-reset", status: 400, body: { detail: "Invalid recovery key" } }]);
    render(<ResetPasswordPage />);
    await fill();
    await type(/6-digit code/, "123456");
    await userEvent.click(screen.getByRole("button", { name: "Reset password" }));
    expect(await screen.findByText("Invalid recovery key")).toBeInTheDocument();
  });
});
