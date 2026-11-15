import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Whether the signed-in account's email address is verified (GET /auth/me).
 *  null while loading or if it couldn't be read: callers then don't restrict anything
 *  (the API enforces it anyway: an unverified sender can't have shares emailed). */
export function useEmailVerified(): boolean | null {
  const [verified, setVerified] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    api<{ email_verified?: boolean }>("/auth/me")
      .then((me) => { if (live && typeof me.email_verified === "boolean") setVerified(me.email_verified); })
      .catch(() => { /* unknown: leave null */ });
    return () => { live = false; };
  }, []);
  return verified;
}
