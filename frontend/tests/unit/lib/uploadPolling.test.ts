import { afterEach, describe, expect, it, vi } from "vitest";
import { POLL_FIRST_MS, POLL_MAX_MS, pollDelay } from "@/app/dashboard/components/useDashboardData";
import { keepSessionAlive, SESSION_REFRESH_MS } from "@/app/dashboard/components/useUploadManager";

describe("pollDelay", () => {
  it("starts at 2 s and slows down to at most 30 s", () => {
    expect(pollDelay(0)).toBe(POLL_FIRST_MS);
    expect(pollDelay(1)).toBeGreaterThan(POLL_FIRST_MS);
    expect(pollDelay(50)).toBe(POLL_MAX_MS);
  });
});

describe("keepSessionAlive", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("refreshes the session while an upload runs, and stops when told", async () => {
    vi.useFakeTimers();
    const f = vi.fn(async (_url: string) => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", f);
    const stop = keepSessionAlive();
    await vi.advanceTimersByTimeAsync(SESSION_REFRESH_MS * 2 + 10);
    const refreshes = () => f.mock.calls.filter(([u]) => String(u).includes("/auth/session/refresh")).length;
    expect(refreshes()).toBe(2);
    stop();
    await vi.advanceTimersByTimeAsync(SESSION_REFRESH_MS * 2);
    expect(refreshes()).toBe(2);
  });

  it("ignores a failed refresh", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 401 })));
    const stop = keepSessionAlive();
    await vi.advanceTimersByTimeAsync(SESSION_REFRESH_MS + 10);
    stop();
  });
});
