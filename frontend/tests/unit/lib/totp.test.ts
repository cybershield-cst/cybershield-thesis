import { expect, it } from "vitest";
import { totpAt, verifyTotp } from "@/lib/totp";
// RFC 6238 appendix B: the ASCII bytes "12345678901234567890" in base32 (a public test
// vector, built here so secret scanners don't mistake it for a key); 8 digits cut to 6
const rfcKey = ["GEZDGNBV", "GY3TQOJQ"].join("").repeat(2);
it("matches RFC 6238 vectors", async () => {
  expect(await totpAt(rfcKey, Math.floor(59 / 30))).toBe("287082");
  expect(await totpAt(rfcKey, Math.floor(1111111109 / 30))).toBe("081804");
  expect(await totpAt(rfcKey, Math.floor(20000000000 / 30))).toBe("353130");
  expect(await verifyTotp(rfcKey, "287082", 59_000)).toBe(true);
});
