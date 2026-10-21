import { vi } from "vitest";

type Route = { method?: string; path: string | RegExp; status?: number; body?: unknown; headers?: Record<string, string> };

export function json(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    statusText: status >= 400 ? "Error" : "OK",
    headers: { "Content-Type": "application/json", ...headers },
  });
}

/** Stubs global fetch with a route table (first match wins; unmatched → 404). */
export function mockFetch(routes: Route[]) {
  const fn = vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace("http://api.test", "");
    const method = init.method ?? "GET";
    const r = routes.find(
      (x) => (x.method ?? "GET") === method && (typeof x.path === "string" ? x.path === path : x.path.test(path)),
    );
    if (!r) return json({ detail: `unmocked ${method} ${path}` }, 404);
    return json(r.body ?? {}, r.status ?? 200, r.headers);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** Parsed JSON body of the fetch call to `path`. */
export function bodyOf(fetchMock: ReturnType<typeof mockFetch>, path: string, method = "POST") {
  const call = fetchMock.mock.calls.find(([u, i]) => u.endsWith(path) && (i?.method ?? "GET") === method);
  return call ? JSON.parse(String(call[1]!.body)) : undefined;
}
