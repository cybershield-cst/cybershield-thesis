import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.unmock("@/lib/dialog");
const { askConfirm, askText } = await vi.importActual<typeof import("@/lib/dialog")>("@/lib/dialog");

async function settled<T>(p: Promise<T>): Promise<T> {
  let out!: T;
  await act(async () => { out = await p; });
  return out;
}

describe("in-page dialogs", () => {
  it("confirms with the button and is removed afterwards", async () => {
    let answer!: Promise<boolean>;
    act(() => { answer = askConfirm("Delete it?", { confirmLabel: "Delete", danger: true }); });
    expect(await screen.findByRole("dialog", { name: "Delete it?" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(await settled(answer)).toBe(true);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("cancels with the Cancel button or Escape", async () => {
    let answer!: Promise<boolean>;
    act(() => { answer = askConfirm("Revoke?"); });
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await settled(answer)).toBe(false);

    act(() => { answer = askConfirm("Revoke?"); });
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    expect(await settled(answer)).toBe(false);
  });

  it("asks for text, starting from the current value, and submits with Enter", async () => {
    let answer!: Promise<string | null>;
    act(() => { answer = askText("Rename file", { initial: "a.jpg" }); });
    const input = await screen.findByRole("textbox", { name: "Rename file" });
    expect(input).toHaveValue("a.jpg");
    expect(input).toHaveFocus();
    await userEvent.clear(input);
    await userEvent.type(input, "b.jpg{Enter}");
    expect(await settled(answer)).toBe("b.jpg");
  });

  it("gives null when a text question is cancelled", async () => {
    let answer!: Promise<string | null>;
    act(() => { answer = askText("Folder name"); });
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await settled(answer)).toBeNull();
  });
});
