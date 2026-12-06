import { describe, expect, it, vi } from "vitest";
import { api, apiRaw, ApiError, fileNameFrom, formatBytes, post, saveBlob } from "@/lib/api";
import { json, mockFetch } from "../../helpers";

describe("apiRaw", () => {
  it("prefixes API_URL, sends cookies and JSON content type", async () => {
    const f = mockFetch([{ path: "/x" }]);
    await apiRaw("/x", { headers: { "X-A": "1" } });
    expect(f).toHaveBeenCalledWith("http://api.test/x", expect.objectContaining({
      credentials: "include",
      headers: { "Content-Type": "application/json", "X-A": "1" },
    }));
  });

  it("does not set a content type for FormData", async () => {
    const f = mockFetch([{ method: "POST", path: "/up" }]);
    await apiRaw("/up", { method: "POST", body: new FormData() });
    expect(f.mock.calls[0][1]!.headers).toBeUndefined();
  });

  it("throws ApiError with string detail", async () => {
    mockFetch([{ path: "/x", status: 400, body: { detail: "bad input" } }]);
    await expect(apiRaw("/x")).rejects.toMatchObject({ status: 400, message: "bad input" });
  });

  it("joins validation error arrays", async () => {
    mockFetch([{ path: "/x", status: 422, body: { detail: [{ msg: "a" }, { msg: "b" }] } }]);
    await expect(apiRaw("/x")).rejects.toThrow("a; b");
  });

  it("falls back to status text for non-JSON errors", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("oops", { status: 500, statusText: "Server Error" })));
    await expect(apiRaw("/x")).rejects.toThrow("500 Server Error");
  });

  it("returns generic timeout message on 504", async () => {
    mockFetch([{ path: "/x", status: 504, body: { detail: "gateway timeout" } }]);
    await expect(apiRaw("/x")).rejects.toMatchObject({
      status: 504,
      message: "The request timed out. Please try again shortly.",
    });
  });

  it.each([502, 503])("shows the API's own explanation on %i", async (status) => {
    mockFetch([{ path: "/x", status, body: { detail: "Could not send the code, try again" } }]);
    const e = await apiRaw("/x").catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.message).toBe("Could not send the code, try again");
  });

  it.each([502, 503])("says the service is unavailable on a bare %i from the proxy", async (status) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>Bad Gateway</html>", { status })));
    const e = await apiRaw("/x").catch((x) => x);
    expect(e.message).toMatch(/unavailable right now/);
  });

  it.each([
    [400, "Missing or invalid bot verification token (Turnstile)."],
    [403, "Bot verification failed. Please reload the page and try again."],
    [502, "Could not verify bot challenge. Please try again."],
  ])("explains a refused bot check (%i)", async (status, detail) => {
    mockFetch([{ path: "/x", status, body: { detail } }]);
    const e = await apiRaw("/x").catch((x) => x);
    expect(e.message).toMatch(/couldn't confirm you're not a bot/);
  });

  it("reports a missing bot-check configuration as it is", async () => {
    mockFetch([{ path: "/x", status: 503, body: { detail: "Bot verification is not configured." } }]);
    const e = await apiRaw("/x").catch((x) => x);
    expect(e.message).toBe("Bot verification is not configured.");
  });
});

describe("429 responses", () => {
  it("adds the wait from Retry-After", async () => {
    mockFetch([{ path: "/x", status: 429, body: { detail: "Share is temporarily locked." }, headers: { "Retry-After": "900" } }]);
    await expect(api("/x")).rejects.toThrow("Share is temporarily locked. Try again in 15 minutes.");
  });

  it("leaves short waits and messages that already say when alone", async () => {
    mockFetch([{ path: "/a", status: 429, body: { detail: "In progress, please retry" }, headers: { "Retry-After": "1" } }]);
    await expect(api("/a")).rejects.toThrow(/^In progress, please retry$/);
    mockFetch([{ path: "/b", status: 429, body: { detail: "Locked. Please try again in 3 minutes." }, headers: { "Retry-After": "180" } }]);
    await expect(api("/b")).rejects.toThrow(/^Locked. Please try again in 3 minutes.$/);
  });
});

describe("api / post", () => {
  it("parses JSON", async () => {
    mockFetch([{ path: "/x", body: { a: 1 } }]);
    expect(await api("/x")).toEqual({ a: 1 });
  });

  it("returns undefined on 204", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(null, 204)));
    expect(await api("/x")).toBeUndefined();
  });

  it("post serialises the body, or sends none", async () => {
    const f = mockFetch([{ method: "POST", path: "/p" }]);
    await post("/p", { a: 1 });
    await post("/p");
    expect(f.mock.calls[0][1]!.body).toBe('{"a":1}');
    expect(f.mock.calls[1][1]!.body).toBeUndefined();
  });
});

describe("helpers", () => {
  it("saveBlob clicks a temporary download link, and revokes its URL later", () => {
    vi.useFakeTimers();
    try {
      const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
      saveBlob(new Blob(["x"]), "f.txt");
      expect(click).toHaveBeenCalled();
      expect(document.querySelector("a[download]")).toBeNull();
      // Revoking at once can cancel the download in Safari and Firefox
      expect(URL.revokeObjectURL).not.toHaveBeenCalled();
      vi.advanceTimersByTime(60_000);
      expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:mock");
    } finally {
      vi.useRealTimers();
    }
  });

  it("fileNameFrom reads RFC 5987 filenames", () => {
    const res = new Response(null, { headers: { "Content-Disposition": "attachment; filename*=UTF-8''my%20file.jpg" } });
    expect(fileNameFrom(res, "fb")).toBe("my file.jpg");
    expect(fileNameFrom(new Response(null), "fb")).toBe("fb");
  });

  it.each([
    [0, "0 B"], [1023, "1023 B"], [1024, "1.0 KB"], [1536, "1.5 KB"],
    [1048576, "1.0 MB"], [1073741824, "1.0 GB"], [1099511627776, "1024.0 GB"],
  ])("formatBytes(%i) = %s", (n, s) => expect(formatBytes(n)).toBe(s));
});
