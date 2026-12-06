import { afterEach, expect, it } from "vitest";
import { loginPath, safeNext } from "@/lib/next";

afterEach(() => history.replaceState(null, "", "/"));

it("loginPath carries the current page, except from the landing or sign-in page", () => {
  history.replaceState(null, "", "/reports?x=1");
  expect(loginPath()).toBe("/login?next=%2Freports%3Fx%3D1");
  history.replaceState(null, "", "/");
  expect(loginPath()).toBe("/login");
  history.replaceState(null, "", "/login?next=%2Fx");
  expect(loginPath()).toBe("/login");
});

it("safeNext follows only paths on this site", () => {
  expect(safeNext("/dashboard?folder=1")).toBe("/dashboard?folder=1");
  for (const bad of [null, "", "https://evil.test", "//evil.test", "/\\evil.test", "javascript:alert(1)"]) {
    expect(safeNext(bad)).toBe("/dashboard");
  }
});
