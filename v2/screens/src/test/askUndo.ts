/** Ctrl+Z on the Import, Utilities and Albums tabs asks first (CC-098): press it and answer Undo. */
import { act, fireEvent, screen, within } from "@testing-library/react";

export async function ctrlZAndSayYes(): Promise<void> {
  act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
  const q = await screen.findByRole("alertdialog", { name: "Undo the last change?" });
  fireEvent.click(within(q).getByRole("button", { name: "Undo" }));
}
