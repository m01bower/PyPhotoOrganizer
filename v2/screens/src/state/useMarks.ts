/**
 * Marks through ratings.service: Favourite (F), Red X (D), stars (1-5, 0) and colour labels.
 * The loaded summaries are updated from the result, so the grid, details and large view agree;
 * every change offers Undo (ratings.undo_last_apply) and Ctrl+Z.
 */
import { useCallback } from "react";
import { call } from "../api/client";
import type { BatchResult, ColourLabel, PhotoSummary } from "../api/types";
import { useNotices } from "./notices";
import { photoStore } from "./photoStore";
import { reasonsWords } from "./failureWords";

function okIds(ids: number[], result: BatchResult): number[] {
  const failed = new Set(result.failed.map((f) => f.id));
  return ids.filter((id) => !failed.has(id));
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

export interface Marks {
  toggleFavourite: (ids: number[]) => Promise<void>;
  toggleRedX: (ids: number[]) => Promise<void>;
  setRating: (ids: number[], rating: number) => Promise<void>;
  setColour: (ids: number[], label: ColourLabel | null) => Promise<void>;
  undo: () => Promise<void>;
}

/** `onMarked` runs after every mark that went through (the sidebar's counts load again: Trash, ratings). */
export function useMarks(onUndone?: () => void, onMarked?: () => void): Marks {
  const { notify, fail } = useNotices();

  const undo = useCallback(async () => {
    try {
      const r = await call("ratings/undo_last_apply", {});
      notify(r.changed ? `Undone: ${plural(r.changed, "photo")} back as they were` : "Nothing to undo", "info");
      onUndone?.();
    } catch (e) {
      fail(e, "Undo");
    }
  }, [notify, fail, onUndone]);

  const report = useCallback(
    (what: string, ids: number[], result: BatchResult) => {
      const failed = result.failed.length;
      const words = failed
        ? `${what}: ${plural(result.changed, "photo")} changed, ${failed} could not be (${reasonsWords(result.failed)})`
        : `${what}: ${plural(ids.length, "photo")}`;
      notify(words, failed ? "warn" : "done", { label: "Undo", run: () => void undo() });
    },
    [notify, undo],
  );

  const noneChosen = useCallback(() => {
    notify("Choose a photo first: click one in the grid.", "info");
  }, [notify]);

  const toggle = useCallback(
    async (fn: "ratings/toggle_favourite" | "ratings/toggle_red_x", field: "favourite" | "red_x", ids: number[]) => {
      if (!ids.length) return noneChosen();
      try {
        const r = await call(fn, { photo_ids: ids });
        const on = r.action === "added";
        photoStore.patch(okIds(ids, r), (p: PhotoSummary) => ({ ...p, [field]: on }));
        const name = field === "favourite" ? "Favourite" : "Red X";
        report(`${name} ${on ? "on" : "off"}`, ids, r);
        onMarked?.();
      } catch (e) {
        fail(e, field === "favourite" ? "Favourite" : "Red X");
      }
    },
    [fail, report, noneChosen, onMarked],
  );

  const toggleFavourite = useCallback((ids: number[]) => toggle("ratings/toggle_favourite", "favourite", ids), [toggle]);
  const toggleRedX = useCallback((ids: number[]) => toggle("ratings/toggle_red_x", "red_x", ids), [toggle]);

  const setRating = useCallback(
    async (ids: number[], rating: number) => {
      if (!ids.length) return noneChosen();
      try {
        const r = await call("ratings/set_rating", { photo_ids: ids, rating });
        photoStore.patch(okIds(ids, r), (p) => ({ ...p, rating }));
        report(rating ? `${rating} star${rating === 1 ? "" : "s"}` : "Stars cleared", ids, r);
        onMarked?.();
      } catch (e) {
        fail(e, "Stars");
      }
    },
    [fail, report, noneChosen, onMarked],
  );

  const setColour = useCallback(
    async (ids: number[], label: ColourLabel | null) => {
      if (!ids.length) return noneChosen();
      try {
        const r = await call("ratings/set_colour_label", { photo_ids: ids, label });
        photoStore.patch(okIds(ids, r), (p) => ({ ...p, colour_label: label }));
        report(label ? `Colour label ${label}` : "Colour label cleared", ids, r);
        onMarked?.();
      } catch (e) {
        fail(e, "Colour label");
      }
    },
    [fail, report, noneChosen, onMarked],
  );

  return { toggleFavourite, toggleRedX, setRating, setColour, undo };
}
