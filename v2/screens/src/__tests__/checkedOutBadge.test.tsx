/**
 * The Checked out badge (CC-060): every grid draws it through Thumb and PhotoCell, the large view in words,
 * and Settings › Appearance turns it off and on at once (off: the engine is not asked at all).
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { PhotoCell } from "../components/PhotoCell";
import { CheckedOutBadge, Thumb, checkedOutStore } from "../components/Thumb";
import { AppearancePage } from "../settings/AppearancePage";
import { readShowCheckedOut, saveShowCheckedOut } from "../settings/appearance";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  engine.on("checkout/list_checked_out_photos", (p) => (p.photo_ids as number[]).filter((id) => id === 2));
  saveShowCheckedOut(true);
  checkedOutStore.clear();
});
afterEach(() => {
  cleanup();
  engine.restore();
  saveShowCheckedOut(true);
});

function strip() {
  return render(
    <div>
      {[1, 2, 3].map((id) => (
        <span key={id} data-testid={`p${id}`}>
          <Thumb photo={photo(id)} size="small" />
        </span>
      ))}
    </div>,
  );
}

describe("the Checked out badge", () => {
  it("shows on the photo that is out, asking the engine once for all the photos drawn together", async () => {
    strip();
    await waitFor(() => expect(within(screen.getByTestId("p2")).getByLabelText("Checked out")).toBeInTheDocument());
    expect(within(screen.getByTestId("p1")).queryByLabelText("Checked out")).toBeNull();
    expect(within(screen.getByTestId("p3")).queryByLabelText("Checked out")).toBeNull();
    expect(engine.callsTo("checkout/list_checked_out_photos")).toEqual([{ photo_ids: [1, 2, 3] }]);
  });

  it("PhotoCell shows it, and the large view says it in full", async () => {
    const { container } = render(<PhotoCell photo={photo(2)} photoId={2} size="medium" selected={false} focused={false} />);
    await waitFor(() => expect(container.querySelector('[data-mark="checked-out"]')).not.toBeNull());
    render(<CheckedOutBadge photo={photo(2)} large />);
    expect(screen.getByText("Checked out")).toBeInTheDocument();
  });

  it("the setting hides it at once, and while off the engine is not asked", async () => {
    saveShowCheckedOut(false);
    strip();
    await act(async () => new Promise((r) => setTimeout(r, 10)));
    expect(screen.queryByLabelText("Checked out")).toBeNull();
    expect(engine.callsTo("checkout/list_checked_out_photos")).toEqual([]);
    act(() => saveShowCheckedOut(true));
    await waitFor(() => expect(within(screen.getByTestId("p2")).getByLabelText("Checked out")).toBeInTheDocument());
  });

  it("Settings › Appearance has the switch, on by default, and turning it off hides the badges", async () => {
    localStorage.removeItem("pyphoto.checkedOutBadge");
    expect(readShowCheckedOut()).toBe(true);
    strip();
    render(<AppearancePage choice="dark" onChoose={() => undefined} />);
    await waitFor(() => expect(within(screen.getByTestId("p2")).getByLabelText("Checked out")).toBeInTheDocument());
    const sw = screen.getByRole("switch", { name: /Show a Checked out badge on photos out for editing/ });
    expect(sw).toHaveAttribute("aria-checked", "true");
    fireEvent.click(sw);
    expect(readShowCheckedOut()).toBe(false);
    expect(screen.getByRole("switch", { name: /Show a Checked out badge/ })).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByLabelText("Checked out")).toBeNull();
  });

  it("every grid gets it: Thumb, PhotoCell and compare draw the one badge", () => {
    const src = (p: string) => readFileSync(join(__dirname, "..", p), "utf8");
    expect(src("components/Thumb.tsx")).toMatch(/<CheckedOutBadge photo=\{photo\} \/>/);
    expect(src("components/PhotoCell.tsx")).toMatch(/<CheckedOutBadge photo=\{photo\} \/>/);
    expect(src("components/LargeView.tsx")).toMatch(/<CheckedOutBadge photo=\{photo\} large \/>/);
    expect(src("similar/CompareWindow.tsx")).toMatch(/<CheckedOutBadge photo=\{col.photo\} \/>/);
  });
});
