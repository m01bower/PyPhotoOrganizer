/** CC-098: Ctrl+Z on the Import, Utilities and Albums tabs asks first, in the app (never a browser dialog); elsewhere it undoes as before. */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useEffect } from "react";
import { expect, it, vi } from "vitest";
import { NoticeProvider, UNDO_QUESTION, useAskBeforeUndo, useNotices } from "./notices";

function Change({ run, ask }: { run: () => void; ask: boolean }) {
  const { notify } = useNotices();
  useEffect(() => notify("Put 3 photos in Rome", "done", { label: "Undo", run }), [notify, run]);
  return ask ? <Asks /> : null;
}
function Asks() {
  useAskBeforeUndo();
  return null;
}
const ctrlZ = () => act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));

it("asks before undoing where a tab asks for it; Keep it changes nothing, Undo takes it back", async () => {
  const run = vi.fn();
  const confirm = vi.spyOn(window, "confirm");
  render(<NoticeProvider><Change run={run} ask /></NoticeProvider>);
  ctrlZ();
  const q = await screen.findByRole("alertdialog", { name: UNDO_QUESTION });
  expect(q).toHaveTextContent("Put 3 photos in Rome");
  fireEvent.click(screen.getByText("Keep it"));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(run).not.toHaveBeenCalled();
  ctrlZ();
  fireEvent.click(await screen.findByText("Undo"));
  await waitFor(() => expect(run).toHaveBeenCalledTimes(1));
  expect(confirm).not.toHaveBeenCalled();
});

it("Esc keeps the change", async () => {
  const run = vi.fn();
  render(<NoticeProvider><Change run={run} ask /></NoticeProvider>);
  ctrlZ();
  await screen.findByRole("alertdialog");
  act(() => void fireEvent.keyDown(window, { key: "Escape" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(run).not.toHaveBeenCalled();
});

it("other screens undo at once, as before", async () => {
  const run = vi.fn();
  render(<NoticeProvider><Change run={run} ask={false} /></NoticeProvider>);
  ctrlZ();
  await waitFor(() => expect(run).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("alertdialog")).toBeNull();
});
