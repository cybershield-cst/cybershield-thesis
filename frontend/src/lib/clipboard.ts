"use client";

import { useEffect, useRef, useState } from "react";

export type CopyState = "idle" | "copied" | "failed";

export const COPY_RESET_MS = 2000;

/** Select an element's text, so the user can copy it by hand. */
function selectText(el: HTMLElement | null) {
  const selection = el ? window.getSelection() : null;
  if (!el || !selection) return;
  const range = document.createRange();
  range.selectNodeContents(el);
  selection.removeAllRanges();
  selection.addRange(range);
}

/** Copy to the clipboard, which can be missing or refuse (plain HTTP, older iOS, some
 *  in-app browsers). Then the text in `fallback` is selected for a manual copy instead
 *  of the button silently doing nothing. The state goes back to "idle" after a moment. */
export function useCopy() {
  const [state, setState] = useState<CopyState>("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  function show(next: CopyState) {
    setState(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), next === "failed" ? COPY_RESET_MS * 3 : COPY_RESET_MS);
  }

  async function copy(text: string, fallback?: HTMLElement | null) {
    try {
      if (!navigator.clipboard) throw new Error("no clipboard");
      await navigator.clipboard.writeText(text);
      show("copied");
    } catch {
      selectText(fallback ?? null);
      show("failed");
    }
  }

  return { state, copy };
}

export function copyLabel(state: CopyState, idle: string): string {
  if (state === "copied") return "Copied";
  if (state === "failed") return "Couldn't copy: it's selected, copy it by hand";
  return idle;
}
