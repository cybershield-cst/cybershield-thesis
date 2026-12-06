import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Shared Next.js navigation mock; tests read/adjust these through `nav`
export const nav = {
  push: vi.fn(),
  refresh: vi.fn(),
  pathname: "/",
  params: new URLSearchParams(),
};

// Stable identity, like Next's router: pages list it in effect dependencies
const router = { push: (...a: unknown[]) => nav.push(...a), refresh: () => nav.refresh() };

vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => nav.pathname,
  useSearchParams: () => nav.params,
}));

vi.mock("next/link", async () => {
  const React = await import("react");
  return {
    default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) =>
      React.createElement("a", { href, ...rest }, children),
  };
});

// Pages ask through in-page dialogs (lib/dialog.tsx, tested on its own in dialog.test.tsx).
// Elsewhere they answer from window.confirm / window.prompt, which tests stub per case.
vi.mock("@/lib/dialog", () => ({
  askConfirm: async (message: string) => window.confirm(message),
  askText: async (message: string, opts: { initial?: string } = {}) => window.prompt(message, opts.initial),
}));

vi.mock("qrcode", () => ({ default: { toDataURL: vi.fn(async () => "data:image/png;base64,QR") } }));

URL.createObjectURL = vi.fn(() => "blob:mock");
URL.revokeObjectURL = vi.fn();
window.scrollTo = vi.fn() as never;
window.print = vi.fn();
Element.prototype.scrollIntoView = vi.fn();

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  nav.pathname = "/";
  nav.params = new URLSearchParams();
});
