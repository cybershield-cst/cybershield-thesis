"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

declare global {
  interface Window {
    turnstile?: {
      render: (
        container: HTMLElement | string,
        options: {
          sitekey: string;
          action?: string;
          callback?: (token: string) => void;
          "error-callback"?: (error?: unknown) => void;
          "expired-callback"?: () => void;
          theme?: "auto" | "light" | "dark";
          size?: "normal" | "compact" | "flexible";
        }
      ) => string;
      reset: (widgetId?: string) => void;
      remove: (widgetId: string) => void;
    };
    onloadTurnstileCallback?: () => void;
  }
}

const SCRIPT_BASE = "https://challenges.cloudflare.com/turnstile/v0/api.js";
const SCRIPT_SRC = `${SCRIPT_BASE}?render=explicit`;
// Give up on a script that never arrives (blocked, offline) instead of polling forever
const LOAD_TIMEOUT_MS = 15_000;
const POLL_MS = 50;
const TEST_TOKEN = "test-mock-turnstile-token";

/**
 * Returns the appropriate Cloudflare Turnstile site key for the current environment.
 */
export function getTurnstileSiteKey(): string {
  const envKey = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY;
  if (envKey && envKey.trim().length > 0) {
    return envKey.trim();
  }

  if (typeof window !== "undefined") {
    const host = window.location.hostname;
    if (host === "web.theconsortia.tech") {
      return "0x4AAAAAAFp2OyzlxWMJrWqI"; // Prod
    }
    if (host === "web-staged.theconsortia.tech") {
      return "0x4AAAAAAFp2TqMLmMQt6C6D"; // Staged
    }
  }

  // Cloudflare testing dummy key: always passes on localhost
  return "1x00000000000000000000AA";
}

/**
 * Loads the Turnstile script once (shared by every widget on the page) and calls
 * onReady when window.turnstile exists, or onFail if it can't load. Returns a cleanup.
 */
function waitForTurnstile(onReady: () => void, onFail: () => void): () => void {
  if (window.turnstile) {
    onReady();
    return () => {};
  }

  let script = document.querySelector<HTMLScriptElement>(`script[src^="${SCRIPT_BASE}"]`);
  if (!script) {
    script = document.createElement("script");
    script.src = SCRIPT_SRC;
    script.async = true;
    script.defer = true;
    document.head.appendChild(script);
  }
  const tag = script;

  const startedAt = Date.now();
  const interval = setInterval(() => {
    if (window.turnstile) {
      clearInterval(interval);
      onReady();
    } else if (Date.now() - startedAt > LOAD_TIMEOUT_MS) {
      clearInterval(interval);
      onFail();
    }
  }, POLL_MS);

  const handleError = () => {
    clearInterval(interval);
    // Drop the broken tag so the next mount (e.g. after a reload of the form) retries
    tag.remove();
    onFail();
  };
  tag.addEventListener("error", handleError);

  return () => {
    clearInterval(interval);
    tag.removeEventListener("error", handleError);
  };
}

interface TurnstileProps {
  onVerify: (token: string) => void;
  onError?: () => void;
  onExpire?: () => void;
  className?: string;
  resetKey?: string | number;
  /** Must match the expected_action the backend checks for this endpoint */
  action?: string;
}

export default function Turnstile({
  onVerify,
  onError,
  onExpire,
  className = "turnstile-widget",
  resetKey,
  action,
}: TurnstileProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const widgetIdRef = useRef<string | null>(null);
  const cbRef = useRef({ onVerify, onError, onExpire });
  const prevResetKeyRef = useRef<string | number | undefined>(resetKey);
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    cbRef.current = { onVerify, onError, onExpire };
  });

  useEffect(() => {
    if (prevResetKeyRef.current === resetKey) {
      return;
    }
    prevResetKeyRef.current = resetKey;
    if (resetKey === undefined) return;

    if (process.env.NODE_ENV === "test") {
      cbRef.current.onVerify(TEST_TOKEN);
      return;
    }

    if (widgetIdRef.current && window.turnstile) {
      try {
        window.turnstile.reset(widgetIdRef.current);
      } catch (err) {
        console.warn("[Turnstile] Reset error:", err);
      }
    }
  }, [resetKey]);

  useEffect(() => {
    // If running in jsdom or SSR without DOM, skip gracefully
    if (typeof window === "undefined" || !containerRef.current) return;

    // In unit test / mock environments without external script loading, mock token
    if (process.env.NODE_ENV === "test") {
      cbRef.current.onVerify(TEST_TOKEN);
      return;
    }

    const sitekey = getTurnstileSiteKey();
    let isMounted = true;

    function fail() {
      if (!isMounted) return;
      setLoadFailed(true);
      cbRef.current.onError?.();
    }

    // Callbacks are dropped once this widget instance is torn down
    const whileMounted = <A extends unknown[]>(fn: (...args: A) => void) => (...args: A) => {
      if (isMounted) fn(...args);
    };

    function renderWidget() {
      const container = containerRef.current;
      const canRender = isMounted && container && window.turnstile && !widgetIdRef.current;
      if (!canRender) return;

      try {
        widgetIdRef.current = window.turnstile!.render(container, {
          sitekey,
          action,
          callback: whileMounted((token: string) => cbRef.current.onVerify(token)),
          "error-callback": whileMounted(() => cbRef.current.onError?.()),
          "expired-callback": whileMounted(() => cbRef.current.onExpire?.()),
          theme: "auto",
          size: "flexible",
        });
      } catch (err) {
        console.warn("[Turnstile] Render error:", err);
        fail();
      }
    }

    const stopWaiting = waitForTurnstile(renderWidget, fail);

    // One cleanup for every path, so a widget rendered after a late script load is removed too
    return () => {
      isMounted = false;
      stopWaiting();
      if (widgetIdRef.current && window.turnstile) {
        try {
          window.turnstile.remove(widgetIdRef.current);
        } catch {
          /* ignore cleanup errors */
        }
      }
      widgetIdRef.current = null;
    };
  }, [action]);

  return (
    <>
      <div
        ref={containerRef}
        className={className}
        style={{ minHeight: "44px", width: "100%", margin: "8px 0" }}
      />
      {loadFailed && (
        <p className="error" role="alert">
          The bot check couldn&apos;t load. Allow challenges.cloudflare.com (ad or script blockers can stop it), then
          reload the page.
        </p>
      )}
    </>
  );
}

/**
 * Token state for one Turnstile widget. Tokens are single-use: call reset() after
 * every request that sent one (success or failure) so the next submit gets a fresh token.
 */
export function useTurnstile(action: string) {
  const [token, setToken] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);

  const reset = useCallback(() => {
    setToken(null);
    setResetKey((k) => k + 1);
  }, []);

  const widgetProps = useMemo<TurnstileProps>(
    () => ({
      action,
      resetKey,
      onVerify: setToken,
      onExpire: () => setToken(null),
      onError: () => setToken(null),
    }),
    [action, resetKey]
  );

  const requestOptions = token ? { headers: { "cf-turnstile-response": token } } : undefined;

  return { token, reset, widgetProps, requestOptions };
}
