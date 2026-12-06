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
  return DEV_SITE_KEY;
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
    const script = document.querySelector<HTMLScriptElement>(`script[src^="${SCRIPT_BASE}"]`) ?? appendScriptTag();
    const fail = (reason: string) => {
      script.remove();
      scriptPromise = null;
      reject(new Error(reason));
    };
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
    "then reload the page.",
  challenge:
    "The bot check failed on this device. Try again; if it keeps failing, turn off any VPN, private DNS or " +
    "ad blocker, or open the page in your phone's main browser.",
};

/** Cloudflare's test key, used where no real key is set (local development) */
const DEV_SITE_KEY = "1x00000000000000000000AA";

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
    if (typeof window === "undefined" || !containerRef.current) return;

    if (process.env.NODE_ENV === "test") {
      cbRef.current.onVerify(TEST_TOKEN);
      return;
    }

    const sitekey = getTurnstileSiteKey();
    let isMounted = true;
    setProblem(null);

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
          theme: "light",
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
        style={{ minHeight: "44px", width: "100%" }}
      />
      {problem && (
        <div className="stack-sm">
          <p className="error" role="alert">
            {PROBLEM_TEXT[problem]}
          </p>
          <button type="button" className="btn secondary small" onClick={() => retryCheck(problem, widgetIdRef.current)}>
            {problem === "load" ? "Reload page" : "Try the check again"}
          </button>
        </div>
      )}
    </>
  );
}

/** "load": nothing to retry without the script, so reload; "challenge": run it again. */
function retryCheck(problem: Exclude<Problem, null>, widgetId: string | null) {
  const api = problem === "challenge" ? window.turnstile : undefined;
  try {
    if (!api || !widgetId) throw new Error("nothing to reset");
    api.reset(widgetId);
  } catch {
    window.location.reload();
  }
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

  // Without a token the server refuses the request ("Missing or invalid bot verification
  // token"), so a failed check no longer enables the button. Only where the dev test key
  // is in use (local, possibly offline) may a failed check still submit: the API skips
  // verification there.
  const devKey = failed && getTurnstileSiteKey() === DEV_SITE_KEY;
  const canSubmit = token !== null || devKey;
  const label = (ready: string) => {
    if (canSubmit) return ready;
    return failed ? "Complete the bot check" : "Verifying…";
  };

  return { canSubmit, label, widgetProps, withToken };
}
