import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import VerifyEmailPage from "@/app/verify-email/page";
import { bodyOf, mockFetch } from "../../helpers";

afterEach(() => history.replaceState(null, "", "/"));

describe("VerifyEmailPage", () => {
  it("posts the token from the fragment and confirms", async () => {
    history.replaceState(null, "", "/verify-email/#uid.secret");
    const f = mockFetch([{ method: "POST", path: "/auth/verify-email", body: { verified: true } }]);
    render(<VerifyEmailPage />);
    expect(await screen.findByText("Your email address is verified.")).toBeInTheDocument();
    expect(bodyOf(f, "/auth/verify-email")).toEqual({ token: "uid.secret" });
    expect(window.location.hash).toBe("");  // dropped from the address bar
  });

  it("shows the API's error for a bad or expired link", async () => {
    history.replaceState(null, "", "/verify-email/#uid.bad");
    mockFetch([{ method: "POST", path: "/auth/verify-email", status: 400,
      body: { detail: "This verification link is invalid or has expired" } }]);
    render(<VerifyEmailPage />);
    expect(await screen.findByText("This verification link is invalid or has expired")).toBeInTheDocument();
    expect(screen.getByText(/Resend verification email/)).toBeInTheDocument();
  });

  it("reports an incomplete link without calling the API", () => {
    history.replaceState(null, "", "/verify-email/");
    const f = mockFetch([]);
    render(<VerifyEmailPage />);
    expect(screen.getByText(/This link is incomplete/)).toBeInTheDocument();
    expect(f).not.toHaveBeenCalled();
  });
});
