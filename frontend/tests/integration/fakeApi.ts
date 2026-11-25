import { http, HttpResponse, type JsonBodyType } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll } from "vitest";

/** A small in-memory stand-in for the CyberShield API. It keeps state between
 *  requests, so what one page does (upload, share, trace) shows up on the next. */

export const API = "http://api.test";
export const STORAGE = "http://storage.test";
export const TOTP = "123456"; // the "authenticator" code the fake accepts
export const EMAIL_CODE = "654321"; // the one-time code "emailed" to share recipients

type User = {
  email: string; password: string; display_name: string | null; created_at: string; deactivated_at: string | null;
  recovery_codes: string[]; recovery_key: string; profile: Record<string, unknown>;
};
type Folder = { folder_id: string; name: string; parent_id: string | null; owner: string };
type FileRec = {
  package_id: string; file_name: string; file_size_bytes: number; status: string; created_at: string;
  folder_id: string | null; is_image: boolean; shareable: boolean; owner: string; uploaded: boolean; polls: number;
};
type Share = {
  share_id: string; token: string; owner: string; package_ids: string[]; folder_id: string | null; recipient_email: string;
  title: string; status: string; max_downloads: number; expires_at: string; mode: "proof" | "original"; proof_px: number;
  downloads: Record<string, number>; download_token: string | null;
};
type Report = { report_id: string; owner: string; title: string | null; result: Record<string, unknown>; saved_at: string };

const DEFAULT_PROFILE = {
  creator_name: null, copyright_notice: null, website: null, ai_training: "notAllowed", ai_generative_training: "notAllowed",
  ai_inference: "notAllowed", data_mining: "notAllowed", ai_policy_url: null, report_recipient: "masked",
  report_show_file_name: true, report_show_analyst: false,
};

export const db = {
  users: new Map<string, User>(),
  session: null as string | null,
  mfa: new Map<string, string>(),
  folders: [] as Folder[],
  files: [] as FileRec[],
  shares: [] as Share[],
  deliveries: [] as { mark_id: string; share_id: string; package_id: string; at: string }[],
  traces: new Map<string, Record<string, unknown>>(), // every analysis, saved or not
  reports: [] as Report[],
  n: 0,
};

export function resetDb() {
  db.users.clear(); db.mfa.clear(); db.traces.clear();
  db.session = null; db.folders = []; db.files = []; db.shares = []; db.deliveries = []; db.reports = []; db.n = 0;
}

const id = (p: string) => `${p}${++db.n}`;
const now = () => new Date().toISOString();
const err = (status: number, detail: string) => HttpResponse.json({ detail }, { status });
const ok = (body: JsonBodyType = {}) => HttpResponse.json(body);
/** A binary-ish response. A plain string body, not a Blob: in jsdom the global Blob is
 *  jsdom's, which some Node versions' fetch Response can't read (Node 22 fails, 26 doesn't). */
const image = (data: string, headers: Record<string, string> = {}) =>
  new HttpResponse(data, { headers: { "Content-Type": "image/jpeg", ...headers } });
const body = async <T = Record<string, unknown>>(r: Request) => (await r.json().catch(() => ({}))) as T;
const me = () => (db.session ? db.users.get(db.session) ?? null : null);

/** Seeds a signed-in (or signed-out) account without going through the UI. */
export function seedUser(email = "ana@studio.com", password = "correct horse battery", signedIn = true) {
  db.users.set(email, {
    email, password, display_name: null, created_at: "2025-06-01T00:00:00Z", deactivated_at: null,
    recovery_codes: ["AAAAA-11111", "BBBBB-22222"], recovery_key: "KEY-ONE-TWO", profile: { ...DEFAULT_PROFILE },
  });
  if (signedIn) db.session = email;
  return email;
}

export function seedFile(name = "bride.jpg", over: Partial<FileRec> = {}) {
  const f: FileRec = {
    package_id: id("p"), file_name: name, file_size_bytes: 4096, status: "READY", created_at: now(), folder_id: null,
    is_image: true, shareable: true, owner: db.session!, uploaded: true, polls: 0, ...over,
  };
  db.files.push(f);
  return f;
}

const view = (f: FileRec) => ({
  package_id: f.package_id, file_name: f.file_name, file_size_bytes: f.file_size_bytes, status: f.status,
  created_at: f.created_at, folder_id: f.folder_id, is_image: f.is_image, shareable: f.shareable,
  active_shares: db.shares.filter((s) => s.status === "ACTIVE" && s.package_ids.includes(f.package_id)).length,
});

const shareView = (s: Share) => ({
  share_id: s.share_id, recipient_email: s.recipient_email, title: s.title, status: s.status, max_downloads: s.max_downloads,
  expires_at: s.expires_at, mode: s.mode, proof_px: s.proof_px, gallery: !!s.folder_id, items: s.package_ids.length,
  downloads: Object.values(s.downloads).reduce((a, b) => a + b, 0),
});

function descendants(folderId: string): string[] {
  const kids = db.folders.filter((f) => f.parent_id === folderId).map((f) => f.folder_id);
  return [folderId, ...kids.flatMap(descendants)];
}

const shareByToken = (token: unknown) => db.shares.find((s) => s.token === token);

function claimable(s: Share | undefined) {
  if (!s) return err(404, "This link is not valid");
  if (s.status === "REVOKED") return err(410, "This link has been revoked");
  if (db.users.get(s.owner)?.deactivated_at) return err(403, "This link is not active");
  return null;
}

function sessionFor(b: { token?: string; download_token?: string }) {
  const s = shareByToken(b.token);
  return s && s.download_token && s.download_token === b.download_token ? s : null;
}

function makeTrace(owner: string) {
  const user = db.users.get(owner)!;
  const report_id = id("rep-");
  // The fake "decoder" finds the most recent delivery of this owner's files
  const hit = [...db.deliveries].reverse().find((d) => db.shares.find((s) => s.share_id === d.share_id)?.owner === owner);
  const common = {
    analysis: { report_id, analysed_at: now(), analysed_by: user.email, file_name: "found-online.jpg", sha256: "f00d", resync_sizes_checked: 2 },
    registration: { attempted: false },
    file: { format: "JPEG", width: 1200, height: 800, bytes: 90_000 },
    exif: { present: false, fields: {}, gps: false, tag_count: 0, other_tags: [] },
    xmp: { present: true, fields: { Creator: "Ana" }, ai_opt_out: true },
    provenance: null,
  };
  let result: Record<string, unknown>;
  if (hit) {
    const share = db.shares.find((s) => s.share_id === hit.share_id)!;
    const file = db.files.find((f) => f.package_id === hit.package_id)!;
    result = {
      ...common, found: true, mark_id: hit.mark_id, recipient_email: share.recipient_email, file_name: file.file_name,
      downloaded_at: hit.at, share_id: share.share_id, mode: share.mode,
    };
  } else {
    result = { ...common, found: false, reason: "No watermark from your deliveries was found." };
  }
  db.traces.set(report_id, result);
  return result;
}

export const handlers = [
  // ---- auth ----
  http.post(`${API}/auth/register`, async ({ request }) => {
    const b = await body<{ email: string; password: string }>(request);
    if (db.users.has(b.email)) return err(409, "An account with this email already exists");
    if (String(b.password).length < 12) return err(422, "Password must be at least 12 characters");
    seedUser(b.email, b.password, false);
    const u = db.users.get(b.email)!;
    return ok({ otpauth_uri: `otpauth://totp/CyberShield:${b.email}?secret=JBSWY3DPEHPK3PXP&issuer=CyberShield`, recovery_codes: u.recovery_codes, recovery_key: u.recovery_key });
  }),
  http.post(`${API}/auth/login`, async ({ request }) => {
    const b = await body<{ email: string; password: string }>(request);
    const u = db.users.get(b.email);
    if (!u || u.password !== b.password) return err(401, "Wrong email or password");
    const t = id("mfa-");
    db.mfa.set(t, u.email);
    return ok({ mfa_token: t });
  }),
  http.post(`${API}/auth/mfa/verify`, async ({ request }) => {
    const b = await body<{ mfa_token: string; code?: string; recovery_code?: string }>(request);
    const email = db.mfa.get(b.mfa_token);
    const u = email ? db.users.get(email) : undefined;
    if (!u) return err(401, "Sign-in expired, start again");
    if (b.recovery_code) {
      const i = u.recovery_codes.indexOf(b.recovery_code);
      if (i < 0) return err(401, "Invalid recovery code");
      u.recovery_codes.splice(i, 1); // each works once
    } else if (b.code !== TOTP) return err(401, "Invalid code");
    db.mfa.delete(b.mfa_token);
    db.session = u.email;
    return ok({});
  }),
  http.post(`${API}/auth/logout`, () => { db.session = null; return new HttpResponse(null, { status: 204 }); }),
  http.get(`${API}/auth/me`, () => (me() ? ok({ email: me()!.email, email_verified: true }) : err(401, "Not signed in"))),
  http.get(`${API}/auth/profile`, () => (me() ? ok(me()!.profile) : err(401, "Not signed in"))),
  http.put(`${API}/auth/profile`, async ({ request }) => {
    if (!me()) return err(401, "Not signed in");
    me()!.profile = { ...me()!.profile, ...(await body(request)) };
    return ok(me()!.profile);
  }),
  http.post(`${API}/auth/password-reset`, async ({ request }) => {
    const b = await body<{ email: string; recovery_key: string; new_password: string; code?: string; recovery_code?: string }>(request);
    const u = db.users.get(b.email);
    if (!u || u.recovery_key !== b.recovery_key) return err(400, "Invalid email or recovery key");
    if (b.recovery_code ? !u.recovery_codes.includes(b.recovery_code) : b.code !== TOTP) return err(401, "Invalid code");
    u.password = b.new_password;
    db.session = null; // all devices signed out
    return ok({});
  }),

  // ---- folders ----
  http.get(`${API}/folders/all`, () => (me() ? ok(db.folders.filter((f) => f.owner === db.session)) : err(401, "Not signed in"))),
  http.get(`${API}/folders/:id/path`, ({ params }) => {
    const path: Folder[] = [];
    for (let f = db.folders.find((x) => x.folder_id === params.id); f; f = db.folders.find((x) => x.folder_id === f!.parent_id)) path.unshift(f);
    return ok(path);
  }),
  http.get(`${API}/folders`, ({ request }) => {
    if (!me()) return err(401, "Not signed in");
    const parent = new URL(request.url).searchParams.get("parent_id");
    return ok(db.folders.filter((f) => f.owner === db.session && f.parent_id === parent));
  }),
  http.post(`${API}/folders`, async ({ request }) => {
    const b = await body<{ name: string; parent_id: string | null }>(request);
    const f = { folder_id: id("f"), name: b.name, parent_id: b.parent_id, owner: db.session! };
    db.folders.push(f);
    return ok(f);
  }),
  http.patch(`${API}/folders/:id`, async ({ params, request }) => {
    const f = db.folders.find((x) => x.folder_id === params.id)!;
    const b = await body<{ name?: string; parent_id?: string }>(request);
    if (b.name) f.name = b.name;
    if (b.parent_id) f.parent_id = b.parent_id === "root" ? null : b.parent_id;
    return ok(f);
  }),
  http.delete(`${API}/folders/:id`, ({ params }) => {
    const gone = descendants(String(params.id));
    db.folders = db.folders.filter((f) => !gone.includes(f.folder_id));
    const files = db.files.filter((f) => f.folder_id && gone.includes(f.folder_id)).map((f) => f.package_id);
    db.files = db.files.filter((f) => !files.includes(f.package_id));
    db.shares.forEach((s) => { if (s.package_ids.some((p) => files.includes(p))) s.status = "REVOKED"; });
    return new HttpResponse(null, { status: 204 });
  }),

  // ---- files ----
  http.get(`${API}/transfers`, ({ request }) => {
    if (!me()) return err(401, "Not signed in");
    const folder = new URL(request.url).searchParams.get("folder_id");
    const list = db.files.filter((f) => f.owner === db.session && f.uploaded && f.folder_id === folder);
    // Processing finishes after the page has polled once
    list.forEach((f) => { if (f.status === "PROCESSING" && f.polls++ >= 1) f.status = "READY"; });
    return ok(list.map(view));
  }),
  http.post(`${API}/transfers`, async ({ request }) => {
    if (!me()) return err(401, "Not signed in");
    const b = await body<{ file_name: string; file_size_bytes: number; folder_id: string | null; rights_confirmed: boolean; accept_terms: boolean }>(request);
    const f = seedFile(b.file_name, {
      file_size_bytes: b.file_size_bytes, folder_id: b.folder_id, status: "PROCESSING", uploaded: false,
      is_image: /\.(png|jpe?g|webp|tiff?|bmp|hei[cf]|mpo)$/i.test(b.file_name), shareable: b.rights_confirmed && b.accept_terms,
    });
    return ok({ package_id: f.package_id, upload_url: `${STORAGE}/put/${f.package_id}` });
  }),
  http.put(`${STORAGE}/put/:id`, () => new HttpResponse(null, { status: 200 })),
  http.post(`${API}/transfers/:id/complete`, ({ params }) => {
    db.files.find((f) => f.package_id === params.id)!.uploaded = true;
    return ok({});
  }),
  http.post(`${API}/transfers/:id/confirm-rights`, async ({ params, request }) => {
    const b = await body<{ rights_confirmed: boolean; accept_terms: boolean }>(request);
    if (!b.rights_confirmed || !b.accept_terms) return err(422, "Both confirmations are required");
    db.files.find((f) => f.package_id === params.id)!.shareable = true;
    return ok({});
  }),
  http.patch(`${API}/transfers/:id`, async ({ params, request }) => {
    const f = db.files.find((x) => x.package_id === params.id)!;
    const b = await body<{ file_name?: string; folder_id?: string }>(request);
    if (b.file_name) f.file_name = b.file_name;
    if (b.folder_id) f.folder_id = b.folder_id === "root" ? null : b.folder_id;
    return ok(view(f));
  }),
  http.delete(`${API}/transfers/:id`, ({ params }) => {
    db.files = db.files.filter((f) => f.package_id !== params.id);
    db.shares.forEach((s) => { if (s.package_ids.includes(String(params.id))) s.status = "REVOKED"; });
    return new HttpResponse(null, { status: 204 });
  }),

  // ---- shares (owner side) ----
  http.get(`${API}/shares`, ({ request }) => {
    const q = new URL(request.url).searchParams;
    const pkg = q.get("package_id"), folder = q.get("folder_id");
    return ok(db.shares.filter((s) => s.owner === db.session && (folder ? s.folder_id === folder : s.package_ids.includes(pkg!))).map(shareView));
  }),
  http.post(`${API}/shares`, async ({ request }) => {
    const u = me();
    if (!u) return err(401, "Not signed in");
    if (u.deactivated_at) return err(403, "Your account is deactivated");
    const b = await body<{ package_id?: string; folder_id?: string; recipient_email: string; max_downloads: number; expires_at: string; email_link: boolean; mode: "proof" | "original"; proof_px?: number }>(request);
    const ids = b.folder_id
      ? db.files.filter((f) => f.folder_id && descendants(b.folder_id!).includes(f.folder_id) && f.status === "READY").map((f) => f.package_id)
      : [b.package_id!];
    const token = id("tok");
    const s: Share = {
      share_id: id("s"), token, owner: u.email, package_ids: ids, folder_id: b.folder_id ?? null, recipient_email: b.recipient_email,
      title: b.folder_id ? db.folders.find((f) => f.folder_id === b.folder_id)!.name : db.files.find((f) => f.package_id === b.package_id)!.file_name,
      status: "ACTIVE", max_downloads: b.max_downloads, expires_at: b.expires_at, mode: b.mode, proof_px: b.proof_px ?? 1200,
      downloads: {}, download_token: null,
    };
    db.shares.push(s);
    return ok({ link: `http://localhost:3000/share#${token}`, emailed: b.email_link });
  }),
  http.post(`${API}/shares/:id/rotate`, ({ params }) => {
    const s = db.shares.find((x) => x.share_id === params.id)!;
    s.token = id("tok");
    s.download_token = null;
    return ok({ link: `http://localhost:3000/share#${s.token}`, emailed: true });
  }),
  http.patch(`${API}/shares/:id`, async ({ params, request }) => {
    const s = db.shares.find((x) => x.share_id === params.id)!;
    Object.assign(s, await body(request));
    return ok(shareView(s));
  }),

  // ---- shares (recipient side, no account) ----
  http.post(`${API}/shares/claim`, async ({ request }) => {
    const s = shareByToken((await body(request)).token);
    const bad = claimable(s);
    if (bad) return bad;
    const [name, domain] = s!.recipient_email.split("@");
    return ok({
      title: s!.title, gallery: !!s!.folder_id, items: s!.package_ids.length, proof: s!.mode === "proof",
      code_sent_to: `${name[0]}***@${domain}`, downloads_per_file: s!.max_downloads,
    });
  }),
  http.post(`${API}/shares/claim/verify`, async ({ request }) => {
    const b = await body<{ token: string; code: string }>(request);
    const s = shareByToken(b.token);
    const bad = claimable(s);
    if (bad) return bad;
    if (b.code !== EMAIL_CODE) return err(400, "Wrong or expired code");
    s!.download_token = id("dt");
    return ok({ download_token: s!.download_token });
  }),
  http.post(`${API}/shares/items`, async ({ request }) => {
    const s = sessionFor(await body(request));
    if (!s) return err(401, "Verify your email first");
    return ok({
      items: s.package_ids.map((p) => {
        const f = db.files.find((x) => x.package_id === p)!;
        return { package_id: p, file_name: f.file_name, file_size_bytes: f.file_size_bytes, is_image: f.is_image, downloads_left: s.max_downloads - (s.downloads[p] ?? 0) };
      }),
    });
  }),
  http.post(`${API}/shares/preview`, async ({ request }) => {
    const s = sessionFor(await body(request));
    return s ? image("img") : err(401, "Verify your email first");
  }),
  http.post(`${API}/shares/download`, async ({ request }) => {
    const b = await body<{ token: string; download_token: string; package_id: string }>(request);
    const s = sessionFor(b);
    if (!s) return err(401, "Verify your email first");
    const used = s.downloads[b.package_id] ?? 0;
    if (used >= s.max_downloads) return err(403, "Download limit reached");
    s.downloads[b.package_id] = used + 1;
    db.deliveries.push({ mark_id: id("mark-"), share_id: s.share_id, package_id: b.package_id, at: now() });
    const name = db.files.find((f) => f.package_id === b.package_id)!.file_name;
    return image("watermarked", { "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(name)}` });
  }),

  // ---- forensics ----
  http.post(`${API}/forensics/trace`, () => (me() ? ok(makeTrace(db.session!)) : err(401, "Not signed in"))),
  http.get(`${API}/forensics/reports`, () => {
    if (!me()) return err(401, "Not signed in");
    return ok(db.reports.filter((r) => r.owner === db.session).map((r) => {
      const a = r.result.analysis as { file_name: string; sha256: string; analysed_at: string };
      return {
        report_id: r.report_id, title: r.title, file_name: a.file_name, sha256: a.sha256, found: r.result.found,
        recipient_email: r.result.recipient_email ?? null, analysed_at: a.analysed_at, saved_at: r.saved_at,
      };
    }));
  }),
  http.post(`${API}/forensics/reports`, async ({ request }) => {
    const b = await body<{ report_id: string; title: string }>(request);
    const result = db.traces.get(b.report_id);
    if (!result) return err(404, "Report not found");
    db.reports.push({ report_id: b.report_id, owner: db.session!, title: b.title || null, result, saved_at: now() });
    return ok({});
  }),
  http.get(`${API}/forensics/reports/:id`, ({ params }) => {
    const r = db.reports.find((x) => x.report_id === params.id && x.owner === db.session);
    return r ? ok({ report_id: r.report_id, title: r.title, result: r.result }) : err(404, "Report not found");
  }),
  http.delete(`${API}/forensics/reports/:id`, ({ params }) => {
    db.reports = db.reports.filter((r) => r.report_id !== params.id);
    return new HttpResponse(null, { status: 204 });
  }),

  // ---- account ----
  http.get(`${API}/account`, () => {
    const u = me();
    return u ? ok({ email: u.email, display_name: u.display_name, created_at: u.created_at, deactivated_at: u.deactivated_at }) : err(401, "Not signed in");
  }),
  http.patch(`${API}/account`, async ({ request }) => {
    const u = me()!;
    u.display_name = (await body<{ display_name: string }>(request)).display_name;
    return ok({ email: u.email, display_name: u.display_name, created_at: u.created_at, deactivated_at: u.deactivated_at });
  }),
  http.post(`${API}/account/password`, async ({ request }) => {
    const u = me()!;
    const b = await body<{ current_password: string; new_password: string; code: string }>(request);
    if (b.current_password !== u.password) return err(401, "Current password is wrong");
    if (b.code !== TOTP) return err(401, "Invalid code");
    u.password = b.new_password;
    return ok({ other_sessions_ended: 1 });
  }),
  http.get(`${API}/account/export`, () => {
    const u = me()!;
    return HttpResponse.json(
      { account: { email: u.email }, files: db.files.filter((f) => f.owner === u.email).map(view), shares: db.shares.filter((s) => s.owner === u.email).map(shareView) },
      { headers: { "Content-Disposition": "attachment; filename*=UTF-8''cybershield-export.json" } },
    );
  }),
  http.post(`${API}/account/deactivate`, async ({ request }) => {
    const u = me()!;
    if ((await body<{ password: string }>(request)).password !== u.password) return err(401, "Wrong password");
    u.deactivated_at = now();
    return ok({ email: u.email, display_name: u.display_name, created_at: u.created_at, deactivated_at: u.deactivated_at });
  }),
  http.post(`${API}/account/reactivate`, () => {
    const u = me()!;
    u.deactivated_at = null;
    return ok({ email: u.email, display_name: u.display_name, created_at: u.created_at, deactivated_at: null });
  }),
  http.post(`${API}/account/delete`, async ({ request }) => {
    const u = me()!;
    const b = await body<{ password: string; code: string; confirm_erasure: boolean; confirm_text: string }>(request);
    if (b.password !== u.password || b.code !== TOTP) return err(401, "Wrong password or code");
    if (!b.confirm_erasure || b.confirm_text !== "DELETE") return err(422, "Confirmation missing");
    db.users.delete(u.email);
    db.files = db.files.filter((f) => f.owner !== u.email);
    db.shares.forEach((s) => { if (s.owner === u.email) s.status = "REVOKED"; });
    db.reports = db.reports.filter((r) => r.owner !== u.email);
    db.session = null;
    return new HttpResponse(null, { status: 204 });
  }),
];

export const server = setupServer(...handlers);

/** jsdom replaces FormData/File with its own classes, which Node's fetch can't read.
 *  Convert an upload to Node's classes on the way out; the page's code is unchanged. */
async function withNodeFormData(fetchImpl: typeof fetch): Promise<typeof fetch> {
  const { File: NodeFile } = await import("node:buffer");
  const NodeFormData = (await new Response(new URLSearchParams("a=1")).formData()).constructor as typeof FormData;
  return async (input, init) => {
    if (init?.body instanceof FormData) {
      const fd = new NodeFormData();
      for (const [k, v] of init.body.entries()) {
        fd.append(k, typeof v === "string" ? v : (new NodeFile([await v.text()], v.name, { type: v.type }) as unknown as File));
      }
      init = { ...init, body: fd };
    }
    return fetchImpl(input, init);
  };
}

/** Call once at the top of each integration test file. */
export function useFakeApi() {
  let mswFetch: typeof fetch;
  beforeAll(async () => {
    server.listen({ onUnhandledRequest: "error" });
    mswFetch = globalThis.fetch;
    globalThis.fetch = await withNodeFormData(mswFetch);
  });
  afterEach(() => { server.resetHandlers(); resetDb(); });
  afterAll(() => { globalThis.fetch = mswFetch; server.close(); });
}
