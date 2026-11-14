import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import NotFound from "@/app/not-found";
import Home from "@/app/page";
import TermsPage from "@/app/terms/page";

describe.each([
  ["Home", Home, "The encrypted transfer vault. Store securely. Share safely. Trace leaks."],
  ["Terms", TermsPage, "Terms of Service"],
  ["Not found", NotFound, "Page not found"],
])("%s page", (_, Page, heading) => {
  it("renders its heading", () => {
    render(<Page />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(heading);
  });

  it("has only internal links that point to real routes or anchors", () => {
    const routes = ["/", "/login", "/register",
      "/dashboard", "/trace", "/reports", "/settings", "/account", "/reset-password", "/share"];
    render(<Page />);
    for (const a of screen.queryAllByRole("link")) {
      const href = a.getAttribute("href") ?? "";
      if (/^(https?:|mailto:)/.test(href)) continue;
      const path = href.split("#")[0];
      if (path) expect(routes, `${href}`).toContain(path);
    }
  });
});
