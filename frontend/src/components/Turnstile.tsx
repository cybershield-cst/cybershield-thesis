"use client";

import { useEffect, useMemo, useRef, useState } from "react";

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
// After this long without the script, tell the user (a late script still renders the widget)
const SLOW_LOAD_MS = 15_000;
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

let scriptPromise: Promise<void> | null = null;

function appendScriptTag(): HTMLScriptElement {
  const script = document.createElement("script");
  script.src = SCRIPT_SRC;
  script.async = true;
  script.defer = true;
  document.head.appendChild(script);
  return script;
}

/**
 * One shared load of the Turnstile script for every widget on the page. It settles
 * only on the script's load or error event (no timeout), so a slow script still
 * resolves. A failed load removes its tag and is forgotten, so the next widget retries.
 */
function loadTurnstileScript(): Promise<void> {
  if (window.turnstile) return Promise.resolve();
  scriptPromise ??= new Promise<void>((resolve, reject) => {
    // Reuse a tag that is still loading (e.g. added by another copy of this module during
    // hot reload) so api.js never runs twice. Failed tags are always removed below.
    const script = document.querySelector<HTMLScriptElement>(`script[src^="${SCRIPT_BASE}"]`) ?? appendScriptTag();
    const fail = (reason: string) => {
      script.remove();
      scriptPromise = null;
      reject(new Error(reason));
    };
    // A blocker can swap api.js for a stub that loads fine but defines nothing
    script.addEventListener("load", () =>
      window.turnstile ? resolve() : fail("Turnstile script loaded but defined no API")
    );
    script.addEventListener("error", () => fail("Turnstile script failed to load"));
  });
  return scriptPromise;
}

type Problem = "load" | "challenge" | null;

const PROBLEM_TEXT: Record<Exclude<Problem, null>, string> = {
  load:
    "The bot check couldn't load. Allow challenges.cloudflare.com (ad or script blockers can stop it), " +
    "then reload the page. You can still try to continue.",
  challenge: "The bot check failed. It retries on its own; if it keeps failing, reload the page.",
};

interface TurnstileProps {
  onVerify: (token: string) => void;
  /** The script couldn't load or the challenge errored; no token is coming for now */
  onError?: () => void;
  /** The widget rendered (possibly after a slow load already reported an error) */
  onLoad?: () => void;
  onExpire?: () => void;
  className?: string;
  resetKey?: string | number;
  /** Must match the expected_action the backend checks for this endpoint */
  action?: string;
}

export default function Turnstile({
  onVerify,
  onError,
  onLoad,
  onExpire,
  className = "turnstile-widget",
  resetKey,
  action,
}: TurnstileProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const widgetIdRef = useRef<string | null>(null);
  const cbRef = useRef({ onVerify, onError, onLoad, onExpire });
  const prevResetKeyRef = useRef<string | number | undefined>(resetKey);
  const [problem, setProblem] = useState<Problem>(null);

  useEffect(() => {
    cbRef.current = { onVerify, onError, onLoad, onExpire };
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
    setProblem(null);

    // Callbacks are dropped once this widget instance is torn down
    const whileMounted = <A extends unknown[]>(fn: (...args: A) => void) => (...args: A) => {
      if (isMounted) fn(...args);
    };
    const report = whileMounted((kind: Exclude<Problem, null>) => {
      setProblem(kind);
      cbRef.current.onError?.();
    });

    function renderWidget() {
      const container = containerRef.current;
      const canRender = isMounted && container && window.turnstile && !widgetIdRef.current;
      if (!canRender) return;

      try {
        widgetIdRef.current = window.turnstile!.render(container, {
          sitekey,
          action,
          callback: whileMounted((token: string) => {
            setProblem(null);
            cbRef.current.onVerify(token);
          }),
          "error-callback": () => report("challenge"),
          "expired-callback": whileMounted(() => cbRef.current.onExpire?.()),
          theme: "auto",
          size: "flexible",
        });
        cbRef.current.onLoad?.();
      } catch (err) {
        console.warn("[Turnstile] Render error:", err);
        report("load");
      }
    }

    const slowTimer = setTimeout(() => report("load"), SLOW_LOAD_MS);
    loadTurnstileScript().then(
      whileMounted(() => {
        clearTimeout(slowTimer);
        setProblem(null);
        renderWidget();
      }),
      () => {
        clearTimeout(slowTimer);
        report("load");
      }
    );

    // One cleanup for every path, so a widget rendered after a late script load is removed too
    return () => {
      isMounted = false;
      clearTimeout(slowTimer);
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
      {problem && (
        <p className="error" role="alert">
          {PROBLEM_TEXT[problem]}
        </p>
      )}
    </>
  );
}

type TokenOptions = { headers: { "cf-turnstile-response": string } } | undefined;

/**
 * Token state for one Turnstile widget. Send requests through withToken: it adds the
 * token header and always resets the widget afterwards, because tokens are single-use.
 */
export function useTurnstile(action: string) {
  const [token, setToken] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [resetKey, setResetKey] = useState(0);

  const widgetProps = useMemo<TurnstileProps>(
    () => ({
      action,
      resetKey,
      onVerify: (t: string) => {
        setFailed(false);
        setToken(t);
      },
      onExpire: () => setToken(null),
      // A late script rendered the widget after all: wait for its token again
      onLoad: () => setFailed(false),
      onError: () => {
        setToken(null);
        setFailed(true);
      },
    }),
    [action, resetKey]
  );

  async function withToken<T>(send: (options: TokenOptions) => Promise<T>): Promise<T> {
    try {
      return await send(token ? { headers: { "cf-turnstile-response": token } } : undefined);
    } finally {
      setToken(null);
      setResetKey((k) => k + 1);
    }
  }

  // Wait for a token, unless the widget failed: then the request goes without one and the
  // backend decides (it skips the check in local dev, otherwise it answers with a clear error)
  const canSubmit = token !== null || failed;
  // Button text while the bot check is still running, so a disabled button doesn't look broken
  const label = (ready: string) => (canSubmit ? ready : "Verifying…");

  return { canSubmit, label, widgetProps, withToken };
}

