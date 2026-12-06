"use client";

import { useEffect, useId, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

/* In-page replacements for window.confirm and window.prompt. Some Android WebViews and
 * in-app browsers (Instagram, mail apps) return null/false from those without showing
 * anything, so the button seemed to do nothing (bugs.md #16). Each call mounts its own
 * dialog, so it works from any page or component without a provider. */

type ConfirmOptions = { confirmLabel?: string; danger?: boolean };
type TextOptions = { initial?: string; confirmLabel?: string };

type DialogProps = {
  message: string;
  input?: { initial: string };
  confirmLabel: string;
  danger?: boolean;
  onClose: (value: string | null) => void;
};

/** Focus the first control (selecting its text), close on Escape, and give focus back
 *  to where it was when the dialog goes. */
function useDialogFocus(firstRef: React.RefObject<HTMLInputElement & HTMLButtonElement | null>,
                        onClose: (value: string | null) => void) {
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const first = firstRef.current;
    first?.focus();
    if (first instanceof HTMLInputElement) first.select();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose(null);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      previous?.focus();
    };
  }, [firstRef, onClose]);
}

function DialogButtons({ confirmLabel, danger, confirmRef, onCancel }: {
  confirmLabel: string;
  danger?: boolean;
  confirmRef?: React.Ref<HTMLButtonElement>;
  onCancel: () => void;
}) {
  return (
    <div className="row" style={{ justifyContent: "flex-end" }}>
      <button type="button" className="btn secondary" onClick={onCancel}>Cancel</button>
      <button ref={confirmRef} className={danger ? "btn danger-solid" : "btn"}>{confirmLabel}</button>
    </div>
  );
}

function InPageDialog({ message, input, confirmLabel, danger, onClose }: DialogProps) {
  const [value, setValue] = useState(input?.initial ?? "");
  const titleId = useId();
  const firstRef = useRef<HTMLInputElement & HTMLButtonElement>(null);
  useDialogFocus(firstRef, onClose);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    onClose(input ? value : "ok");
  }

  function onBackdrop(e: React.MouseEvent) {
    if (e.target === e.currentTarget) onClose(null);
  }

  return (
    <div className="modal-backdrop" onMouseDown={onBackdrop}>
      <form className="modal-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId} onSubmit={submit}>
        <p id={titleId} style={{ margin: 0 }}>{message}</p>
        {input && (
          <input ref={firstRef} aria-labelledby={titleId} value={value} onChange={(e) => setValue(e.target.value)} />
        )}
        <DialogButtons confirmLabel={confirmLabel} danger={danger} onCancel={() => onClose(null)}
                       confirmRef={input ? undefined : firstRef} />
      </form>
    </div>
  );
}

function open(props: Omit<DialogProps, "onClose">): Promise<string | null> {
  return new Promise((resolve) => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host);
    let done = false;
    const onClose = (value: string | null) => {
      if (done) return;
      done = true;
      resolve(value);
      // After this event, so React isn't unmounting the tree it is dispatching into
      setTimeout(() => {
        root.unmount();
        host.remove();
      });
    };
    root.render(<InPageDialog {...props} onClose={onClose} />);
  });
}

/** Ask a yes/no question. Resolves true for the confirm button, false for Cancel/Escape. */
export async function askConfirm(message: string, opts: ConfirmOptions = {}): Promise<boolean> {
  const r = await open({ message, confirmLabel: opts.confirmLabel ?? "OK", danger: opts.danger });
  return r !== null;
}

/** Ask for a line of text. Resolves the text as typed, or null for Cancel/Escape. */
export function askText(message: string, opts: TextOptions = {}): Promise<string | null> {
  return open({ message, input: { initial: opts.initial ?? "" }, confirmLabel: opts.confirmLabel ?? "OK" });
}
