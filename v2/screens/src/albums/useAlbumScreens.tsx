/**
 * Photo Review's hook into the album screens (C9; Spec 7, Album tree editor, Saved filters and Add
 * to album): the Albums tab (editor), the sidebar's New album, Add to album… (key A, right-click and
 * the selection bar) and the filter bar's Save as album…. After a change the grid and the sidebar's
 * Albums section are reloaded. editorOpen and close() let the top bar show and leave the Albums tab.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { isEmptyFilter } from "../api/filters";
import type { Filter } from "../api/types";
import { useNotices } from "../state/notices";
import { AddToAlbum } from "./AddToAlbum";
import { AlbumEditor } from "./AlbumEditor";
import { NewAlbumDialog } from "./NewAlbumDialog";
import { SaveAsAlbum } from "./SaveAsAlbum";
import "./albums.css";

type Shown = null | { kind: "editor"; filter: Filter | null } | { kind: "new" } | { kind: "add"; ids: number[] } | { kind: "save"; filter: Filter };

export function useAlbumScreens({ selectedIds, filter, onChanged, onOpenLarge, editorTools }: {
  selectedIds: number[];
  /** The filter in use (sidebar node and filter bar together); null when every photo is shown. */
  filter: Filter | null;
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number) => void;
  /** Buttons for the album screen's top line (Export to a photo frame…). */
  editorTools?: ReactNode;
}): {
  editor: () => void;
  newAlbum: () => void;
  addToAlbum: () => void;
  saveAsAlbum: () => void;
  editorOpen: boolean;
  close: () => void;
  element: ReactNode;
} {
  const { notify } = useNotices();
  const [shown, setShown] = useState<Shown>(null);
  const latest = useRef({ selectedIds, filter });
  latest.current = { selectedIds, filter };

  // Photo Review's filter is offered for a filter album only when it has rules (All photos has none).
  const editor = useCallback(() => setShown({ kind: "editor", filter: isEmptyFilter(latest.current.filter) ? null : latest.current.filter }), []);
  const newAlbum = useCallback(() => setShown({ kind: "new" }), []);
  const addToAlbum = useCallback(() => {
    const ids = latest.current.selectedIds;
    if (!ids.length) {
      notify("Choose photos first: click one in the grid, or Ctrl+A for all. Then A adds them to an album.");
      return;
    }
    setShown({ kind: "add", ids });
  }, [notify]);
  const saveAsAlbum = useCallback(() => {
    const f = latest.current.filter;
    if (!f) {
      notify("Set a filter first, with the filter bar or the filter window (Ctrl+F). Save as album keeps it as a filter album.");
      return;
    }
    setShown({ kind: "save", filter: f });
  }, [notify]);

  // While a dialog is open its keys stay in it, so Photo Review's keys (D, F, 1–5…) do not reach the grid.
  const dialogOpen = !!shown && shown.kind !== "editor";
  useEffect(() => {
    if (!dialogOpen) return;
    const stop = (e: KeyboardEvent) => e.stopPropagation();
    document.addEventListener("keydown", stop);
    return () => document.removeEventListener("keydown", stop);
  }, [dialogOpen]);

  const close = () => setShown(null);
  const element =
    shown?.kind === "editor" ? (
      <AlbumEditor onClose={close} onChanged={onChanged} onOpenLarge={onOpenLarge} reviewFilter={shown.filter} tools={editorTools} />
    ) : shown?.kind === "new" ? (
      <NewAlbumDialog onClose={close} onMade={onChanged} />
    ) : shown?.kind === "add" ? (
      <AddToAlbum ids={shown.ids} onClose={close} onDone={onChanged} />
    ) : shown?.kind === "save" ? (
      <SaveAsAlbum filter={shown.filter} onClose={close} onMade={onChanged} />
    ) : null;

  return {
    editor,
    newAlbum,
    addToAlbum,
    saveAsAlbum,
    editorOpen: shown?.kind === "editor",
    close,
    element,
  };
}
