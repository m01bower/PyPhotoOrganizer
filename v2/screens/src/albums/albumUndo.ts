/**
 * Undo of album changes (the app's Undo, Ctrl+Z). The engine keeps its own history for what changes the album tree
 * (made, renamed, moved, kind changed, protected, deleted): those are taken back there, and only while the newest
 * change is this album's (CC-090). Every other setting is set back to what it was.
 */
import { call } from "../api/client";
import type { AlbumExport, AlbumExportChange } from "../api/types";

/** The engine takes back its newest album change, when it is this album's. */
export const undoTreeChange = (albumId: number) => () => call("albums/undo_album_change", { album_id: albumId });

/** How an export setting change is undone: what it was before, or why it can't be set back by itself. */
export function exportUndo(before: AlbumExport, changes: AlbumExportChange): { back: AlbumExportChange } | { final: string } {
  if ("target_type" in changes || "folder" in changes || "google_album_title" in changes) return { final: "choose the earlier place again in this album's export." };
  const back: Record<string, unknown> = {};
  for (const k of Object.keys(changes) as (keyof AlbumExport & keyof AlbumExportChange)[]) if (before[k] !== null) back[k] = before[k];
  return { back: back as AlbumExportChange };
}
