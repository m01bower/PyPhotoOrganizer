/**
 * Everything Photo Review needs from the edit screens in one hook, so its own code holds one small block:
 * - openEdit(): key E and right-click › Edit (or a tool of it from the tool bar, chosen when it opens), on the focused photo (the selection, one after another);
 * - openUnderwater(): key U and right-click › Underwater fix, on the selection or the focused photo's dive;
 * - element: the open window, rendered once at the end of Photo Review;
 * The callbacks never change, so Photo Review's key handler can hold them.
 * On closing, the grid goes back to the photo last shown (onReturn, or the way back the opener gave:
 * an album's grid), focused and in view, wherever it was in the grid.
 * - A visit to these windows is one step of the app's Undo once they close (editUndo.ts); inside, they have their own.
 * An edit screen that fails to draw never leaves a dead window: it says so, with the way back
 * (saved changes are in the engine already), and the error goes to the app's log.
 */
import { Component, useCallback, useRef, useState, type ReactNode } from "react";
import { call } from "../api/client";
import { BackToPhotos } from "../components/BackToPhotos";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { EditView, type EditTool } from "./EditView";
import { UnderwaterView } from "./UnderwaterView";
import { EditSession } from "./editUndo";
import { whileChanging } from "../state/pending";
import "./edit.css";
import { CloseButton } from "../components/CloseButton";

interface Options {
  /** The photos an action applies to: the selection, or the focused photo. */
  ids: number[];
  focus: number | null;
  /** Reload the grid after photos were changed. */
  onChanged: () => void;
  /** The grid's way back to the photo last shown in the editor (focus it, keep it in view). */
  onReturn?: (last: number) => void;
}

/** Where an edit screen goes back to: the photo last shown, in the grid it was opened from. */
export type BackTo = (last: number) => void;

/** An edit screen that failed to draw: plain words and the way back, instead of an empty window. */
export class EditFailed extends Component<{ onBack: () => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error) {
    console.error(`The edit screen failed to draw: ${error.stack ?? error.message}`);
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="ed-view" role="dialog" aria-label="Edit view">
        <header className="ed-top">
          <BackToPhotos onBack={this.props.onBack} esc />
          <span className="ed-spacer" />
          <CloseButton onClose={this.props.onBack} />
        </header>
        <div className="ed-main">
          <div className="ed-stage">
            <div className="ed-message error">
              <p>The editor hit a problem and could not show this photo. Your saved changes are kept.</p>
              <button className="btn" onClick={this.props.onBack}>
                Back to photos
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }
}

type Open = { tool?: EditTool; kind: "edit" | "underwater"; ids: number[]; start: number; key: number; back?: BackTo; session: EditSession };

export function useEditScreens({ ids, focus, onChanged, onReturn }: Options) {
  const { notify } = useNotices();
  const [open, setOpen] = useState<Open | null>(null);
  const now = useRef({ ids, focus, onChanged, onReturn });
  now.current = { ids, focus, onChanged, onReturn };
  const opened = useRef(0);

  const target = (what: string, key: string): { ids: number[]; start: number } | null => {
    const { ids: sel, focus: f } = now.current;
    const start = f !== null && sel.includes(f) ? f : sel[0];
    if (start === undefined) {
      notify(`Select a photo first, then press ${key}, or right-click the photo and choose ${what}.`, "info");
      return null;
    }
    return { ids: sel, start };
  };

  // `back`: the grid the screen was opened from (an album's); anything else (a click event) is ignored.
  const openEdit = useCallback((back?: unknown, tool?: EditTool) => {
    const t = target("Edit", "E");
    if (t) setOpen({ kind: "edit", tool, ...t, key: ++opened.current, session: new EditSession(), back: typeof back === "function" ? (back as BackTo) : undefined });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const openUnderwater = useCallback((back?: unknown) => {
    const t = target("Underwater fix", "U");
    if (t) setOpen({ kind: "underwater", ...t, key: ++opened.current, session: new EditSession(), back: typeof back === "function" ? (back as BackTo) : undefined });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** Bring the changed photos' summaries (new thumbnails) and the grid up to date. */
  const refresh = useCallback((ids: number[]) => {
    void Promise.all(ids.map((id) => call("filters/get_photo", { photo_id: id }).then((d) => d.summary).catch(() => null))).then((found) =>
      photoStore.put(found.filter((p): p is NonNullable<typeof p> => p !== null)),
    );
    now.current.onChanged();
  }, []);
  const finished = useCallback((seen: number[], last: number | undefined, back: BackTo | undefined, session: EditSession) => {
    const changed = [...new Set([...seen, ...session.changed])];
    setOpen(null);
    // Back to the photo last shown: the grid focuses it and keeps it in view (it never goes to the top).
    if (last !== undefined) (back ?? now.current.onReturn)?.(last);
    if (!changed.length) return;
    refresh(changed);
    void whileChanging(async () => {
      const u = await session.undo().catch(() => null);
      if (!u) return;
      notify(u.photos === 1 ? "Edited the photo." : `Edited ${u.photos.toLocaleString()} photos.`, "done", { label: "Undo", run: () => u.run().then(() => refresh(changed)) });
    });
  }, [notify, refresh]);

  const element = open && (
    <EditFailed key={open.key} onBack={() => finished([], open.start, open.back, open.session)}>
      {open.kind === "edit" ? (
        <EditView
          key={open.key}
          ids={open.ids}
          startId={open.start}
          tool={open.tool}
          session={open.session}
          onClose={(changed, last) => finished(changed, last, open.back, open.session)}
          onUnderwater={(id) => setOpen({ kind: "underwater", ids: [id], start: id, key: ++opened.current, session: open.session, back: open.back })}
        />
      ) : (
        <UnderwaterView
          key={open.key}
          ids={open.ids}
          startId={open.start}
          session={open.session}
          onClose={(changed, last) => finished(changed, last, open.back, open.session)}
          onEditTools={(id, changed) => {
            if (changed.length) now.current.onChanged();
            setOpen({ kind: "edit", ids: open.ids.includes(id) ? open.ids : [id], start: id, key: ++opened.current, session: open.session, back: open.back });
          }}
        />
      )}
    </EditFailed>
  );

  return { openEdit, openUnderwater, element };
}
