/**
 * Checks an authenticator code against the secret shown at sign-up, in the browser, so a
 * new user proves the app was set up correctly before leaving the only screen that shows
 * the secret (bugs.md #4). RFC 6238 defaults, as pyotp uses: SHA-1, 6 digits, 30 s steps.
 * The server remains the only judge at sign-in; this check sends nothing anywhere.
 */
const BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

export function base32Decode(input: string): Uint8Array {
  const clean = input.toUpperCase().replace(/[^A-Z2-7]/g, "");
  const out: number[] = [];
  let bits = 0;
  let value = 0;
  for (const ch of clean) {
    value = (value << 5) | BASE32.indexOf(ch);
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      out.push((value >>> bits) & 0xff);
    }
  }
  return new Uint8Array(out);
}

export async function totpAt(secret: string, step: number): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw", base32Decode(secret) as BufferSource, { name: "HMAC", hash: "SHA-1" }, false, ["sign"],
  );
  const counter = new DataView(new ArrayBuffer(8));
  counter.setUint32(0, Math.floor(step / 2 ** 32));
  counter.setUint32(4, step >>> 0);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, counter.buffer));
  const offset = mac[mac.length - 1] & 0x0f;
  const binary = new DataView(mac.buffer).getUint32(offset) & 0x7fffffff;
  return String(binary % 1_000_000).padStart(6, "0");
}

/** True if `code` is valid now, or one step either side (clock drift). */
export async function verifyTotp(secret: string, code: string, now = Date.now()): Promise<boolean> {
  const step = Math.floor(now / 30_000);
  for (const s of [step - 1, step, step + 1]) {
    if ((await totpAt(secret, s)) === code) return true;
  }
  return false;
}
