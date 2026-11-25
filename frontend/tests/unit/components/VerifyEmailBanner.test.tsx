import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import VerifyEmailBanner from "@/components/VerifyEmailBanner";
import { mockFetch } from "../../helpers";

describe("VerifyEmailBanner", () => {
  it("is hidden for a verified account", async () => {
    const f = mockFetch([{ path: "/auth/me", body: { email: "a@b.c", email_verified: true } }]);
    const { container } = render(<VerifyEmailBanner />);
    await waitFor(() => expect(f).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("is hidden when the status can't be read", async () => {
    const f = mockFetch([{ path: "/auth/me", status: 401 }]);
    const { container } = render(<VerifyEmailBanner />);
    await waitFor(() => expect(f).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("asks an unverified account to confirm and resends the link", async () => {
    const f = mockFetch([
      { path: "/auth/me", body: { email: "a@b.c", email_verified: false } },
      { method: "POST", path: "/auth/verify-email/resend", body: { verified: false, sent: true } },
    ]);
    render(<VerifyEmailBanner />);
    expect(await screen.findByText("Confirm your email")).toBeInTheDocument();
    expect(screen.getByText(/so CyberShield can email share links for you\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Resend email" }));
    expect(await screen.findByText(/Check your inbox/)).toBeInTheDocument();
    expect(f).toHaveBeenCalledWith("http://api.test/auth/verify-email/resend", expect.objectContaining({ method: "POST" }));
  });

  it("shows the rate-limit message", async () => {
    mockFetch([
      { path: "/auth/me", body: { email: "a@b.c", email_verified: false } },
      { method: "POST", path: "/auth/verify-email/resend", status: 429,
        body: { detail: "Too many verification emails. Please wait before requesting another." } },
    ]);
    render(<VerifyEmailBanner />);
    await userEvent.click(await screen.findByRole("button", { name: "Resend email" }));
    expect(await screen.findByText(/Too many verification emails/)).toBeInTheDocument();
  });
});
