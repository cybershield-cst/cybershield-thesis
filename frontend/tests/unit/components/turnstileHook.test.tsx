import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useTurnstile } from "@/components/Turnstile";

afterEach(() => vi.unstubAllEnvs());

it("a failed check keeps the button disabled where a real site key is used", () => {
  vi.stubEnv("NEXT_PUBLIC_TURNSTILE_SITE_KEY", "0xREALKEY");
  const { result } = renderHook(() => useTurnstile("login"));
  act(() => result.current.widgetProps.onError!());
  expect(result.current.canSubmit).toBe(false);
  expect(result.current.label("Continue")).toBe("Complete the bot check");
  act(() => result.current.widgetProps.onVerify("tok"));
  expect(result.current.canSubmit).toBe(true);
  expect(result.current.label("Continue")).toBe("Continue");
});

it("with the development test key a failed check may still submit (the API skips the check)", () => {
  const { result } = renderHook(() => useTurnstile("login"));
  act(() => result.current.widgetProps.onError!());
  expect(result.current.canSubmit).toBe(true);
});
