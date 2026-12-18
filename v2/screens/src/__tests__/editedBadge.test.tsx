/**
 * The Edited badge shows in every grid and strip (CC-040, CC-053): the shared Thumb and PhotoCell carry it,
 * and no screen draws a small photo of its own without it.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { DeletedPhoto } from "../api/types";
import { PhotoCell } from "../components/PhotoCell";
import { EditedStore, Thumb, editedStore } from "../components/Thumb";
import { Trash } from "../delete/Trash";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  editedStore.clear();
});
afterEach(() => engine.restore());

/** A summary from a module that does not say whether the photo is edited (albums, similar, Trash...). */
function silent(id: number, extra = {}) {
  const p: Record<string, unknown> = { ...photo(id, extra) };
  delete p.is_edited;
  return p as unknown as ReturnType<typeof photo>;
}

describe("the Edited badge", () => {
  it("PhotoCell shows it for an edited photo, never for one that is not", () => {
    const { container, rerender } = render(<PhotoCell photo={photo(1, { is_edited: true })} photoId={1} size="medium" selected={false} focused={false} />);
    expect(container.querySelector('[data-mark="edited"]')).not.toBeNull();
    rerender(<PhotoCell photo={photo(1, { is_edited: false })} photoId={1} size="medium" selected={false} focused={false} />);
    expect(container.querySelector('[data-mark="edited"]')).toBeNull();
    expect(engine.callsTo("filters/list_edited_photos")).toEqual([]); // the summary said: nothing asked
  });

  it("a summary that does not say asks the engine once, for all the photos drawn together", async () => {
    engine.on("filters/list_edited_photos", (p) => (p.photo_ids as number[]).filter((id) => id === 2));
    render(
      <div>
        {[1, 2, 3].map((id) => (
          <span key={id} data-testid={`p${id}`}>
            <Thumb photo={silent(id)} size="small" />
          </span>
        ))}
      </div>,
    );
    await waitFor(() => expect(within(screen.getByTestId("p2")).getByLabelText("Edited")).toBeInTheDocument());
    expect(within(screen.getByTestId("p1")).queryByLabelText("Edited")).toBeNull();
    expect(within(screen.getByTestId("p3")).queryByLabelText("Edited")).toBeNull();
    expect(engine.callsTo("filters/list_edited_photos")).toEqual([{ photo_ids: [1, 2, 3] }]);
  });

  it("asks again after a change (a turn raises the thumbnail version), and never loops on a failure", async () => {
    let edited = false;
    let asked = 0;
    const store = new EditedStore(async () => {
      asked++;
      if (asked === 2) throw new Error("engine away");
      return edited ? [5] : [];
    });
    expect(store.edited(silent(5))).toBeUndefined();
    await waitFor(() => expect(store.edited(silent(5))).toBe(false));
    edited = true;
    expect(store.edited(silent(5, { thumbnail_version: 2 }))).toBeUndefined();
    await waitFor(() => expect(store.edited(silent(5, { thumbnail_version: 2 }))).toBe(false)); // the failed ask
    expect(asked).toBe(2);
    store.clear();
    store.edited(silent(5, { thumbnail_version: 2 }));
    await waitFor(() => expect(store.edited(silent(5, { thumbnail_version: 2 }))).toBe(true));
    expect(asked).toBe(3);
  });

  it("Trash shows it on marked photos and on photos in the vault", async () => {
    engine.on("ratings/list_red_x_photos", () => ({ photos: page([silent(1, { red_x: true })]), count: 1, total_bytes: 1 }));
    const row: DeletedPhoto = { deleted_id: 9, photo: silent(2, { stage: "in_vault" }), deleted: "2026-11-02T10:00:00", reason: "red_x", file_size: 1, purged: null };
    engine.on("vault/list_deleted_photos", () => page([row]));
    engine.on("filters/list_edited_photos", (p) => p.photo_ids);
    const { container } = render(
      <NoticeProvider>
        <Trash start="marked" offerIds={[]} onClose={() => undefined} onChanged={() => undefined} />
      </NoticeProvider>,
    );
    await waitFor(() => expect(container.ownerDocument.querySelectorAll('[data-thumb="1"] [data-mark="edited"]')).toHaveLength(1));
    await waitFor(() => expect(container.ownerDocument.querySelectorAll('[data-thumb="2"] [data-mark="edited"]')).toHaveLength(1));
  });
});

/** Every source file of the screens (tests left out), as text, by its path under src/. */
const SRC = join(__dirname, "..");
function walk(dir: string): string[] {
  return readdirSync(join(SRC, dir), { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? (e.name === "test" || e.name === "__tests__" ? [] : walk(join(dir, e.name))) : e.name.endsWith(".tsx") && !e.name.endsWith(".test.tsx") ? [join(dir, e.name)] : [],
  );
}
const SOURCES: Record<string, string> = Object.fromEntries(walk("").map((p) => [p.split("\\").join("/"), readFileSync(join(SRC, p), "utf8")]));
const src = (path: string) => {
  const text = SOURCES[path];
  if (text === undefined) throw new Error(`no source ${path}`);
  return text;
};

/** Every photo grid and strip, with how it draws its photos. */
const GRIDS: Record<string, RegExp> = {
  "components/PhotoGrid.tsx": /<PhotoCell\b/, // Photos, search results, Just imported, both kinds of album
  "albums/AlbumsTab.tsx": /<PhotoGrid\b/,
  "map/MapPhotos.tsx": /<PhotoCell\b/, // the places/map photo panel
  "map/LocationReview.tsx": /<Thumb\b/,
  "similar/SimilarWindow.tsx": /<Thumb\b/, // stacks and look-alikes
  "similar/SimilarIssue.tsx": /<Thumb\b/,
  "similar/CompareWindow.tsx": /<EditedBadge\b/, // the compare grid
  "review/NeedsReviewWindow.tsx": /<Thumb\b/,
  "review/DuplicatesWindow.tsx": /<Thumb\b/,
  "delete/MarkedSection.tsx": /<Thumb\b/, // Trash
  "delete/VaultSection.tsx": /<Thumb\b/,
  "components/LargeView.tsx": /<Thumb\b/, // the strip under the large photo
};

/**
 * Small photos drawn without Thumb, each with why. The import, edit and export windows belong to other
 * builders this round; their strips are listed so the test names them until they move to Thumb.
 */
const NOT_YET: Record<string, string> = {
  "import/Waiting.tsx": "import approval (another builder's area)",
  "import/Running.tsx": "import progress (another builder's area)",
  "edit/EditView.tsx": "the edit view's strip (another builder's area)",
  "edit/UnderwaterView.tsx": "the underwater fix (another builder's area)",
  "export/CheckOutsWindow.tsx": "checked-out photos (another builder's area)",
  "export/ExportDialog.tsx": "the export preview (another builder's area)",
};

describe("every grid uses the shared thumbnail with the badge", () => {
  it.each(Object.entries(GRIDS))("%s", (path, uses) => {
    expect(src(path)).toMatch(uses);
  });

  it("PhotoCell and Thumb both draw the one EditedBadge", () => {
    expect(src("components/PhotoCell.tsx")).toMatch(/<EditedBadge photo=\{photo\} \/>/);
    expect(src("components/Thumb.tsx")).toMatch(/<EditedBadge photo=\{photo\} \/>/);
  });

  it("no other screen draws a small photo of its own", () => {
    const own = Object.entries(SOURCES)
      .filter(([, text]) => /<img\b[^>]*photoImage\([^)]*"small"/.test(text))
      .map(([path]) => path)
      .sort();
    expect(own).toEqual(Object.keys(NOT_YET).sort());
  });
});
