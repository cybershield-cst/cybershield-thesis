"use client";

import { useEffect, useRef } from "react";

declare global {
  interface Window {
    turnstile?: {
      render: (
        container: HTMLElement | string,
        options: {
          sitekey: string;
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

interface TurnstileProps {
  onVerify: (token: string) => void;
  onError?: () => void;
  onExpire?: () => void;
  className?: string;
  resetKey?: string | number;
}

export default function Turnstile({
  onVerify,
  onError,
  onExpire,
  className = "turnstile-widget",
  resetKey,
}: TurnstileProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const widgetIdRef = useRef<string | null>(null);
  const cbRef = useRef({ onVerify, onError, onExpire });
  const prevResetKeyRef = useRef<string | number | undefined>(resetKey);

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
      cbRef.current.onVerify("test-mock-turnstile-token");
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
      cbRef.current.onVerify("test-mock-turnstile-token");
      return;
    }

    const sitekey = getTurnstileSiteKey();
    let isMounted = true;

    function renderWidget() {
      if (!isMounted || !containerRef.current || !window.turnstile) return;
      if (widgetIdRef.current) return;

      try {
        const id = window.turnstile.render(containerRef.current, {
          sitekey,
          callback: (token: string) => {
            if (isMounted) cbRef.current.onVerify(token);
          },
          "error-callback": () => {
            if (isMounted) cbRef.current.onError?.();
          },
          "expired-callback": () => {
            if (isMounted) cbRef.current.onExpire?.();
          },
          theme: "auto",
          size: "flexible",
        });
        widgetIdRef.current = id;
      } catch (err) {
        console.warn("[Turnstile] Render error:", err);
      }
    }

    if (window.turnstile) {
      renderWidget();
    } else {
      const existingScript = document.querySelector<HTMLScriptElement>(
        'script[src^="https://challenges.cloudflare.com/turnstile/v0/api.js"]'
      );
      if (!existingScript) {
        const script = document.createElement("script");
        script.src =
          "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
        script.async = true;
        script.defer = true;
        script.onload = () => renderWidget();
        document.head.appendChild(script);
      } else {
        const interval = setInterval(() => {
          if (window.turnstile) {
            clearInterval(interval);
            renderWidget();
          }
        }, 50);
        return () => clearInterval(interval);
      }
    }

    return () => {
      isMounted = false;
      if (widgetIdRef.current && window.turnstile) {
        try {
          window.turnstile.remove(widgetIdRef.current);
        } catch {
          /* ignore cleanup errors */
        }
        widgetIdRef.current = null;
      }
    };
  }, []);

  return (
    <div
      ref={containerRef}
      className={className}
      style={{ minHeight: "44px", width: "100%", margin: "8px 0" }}
    />
  );
}
