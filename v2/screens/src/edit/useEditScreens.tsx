/**
 * Everything Photo Review needs from the edit screens in one hook, so its own code holds one small block:
 * - openEdit(): key E and Actions › Edit, on the focused photo (the selection, one after another);
 * - openUnderwater(): key U and Actions › Underwater fix, on the selection or the focused photo's dive;
 * - element: the open window, rendered once at the end of Photo Review;
 * - selectionButton: "Underwater fix U" for the selection bar (board UnderwaterStart).
 * The callbacks never change, so Photo Review's key handler can hold them.
 */
import { Waves } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { call } from "../api/client";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { EditView } from "./EditView";
import { UnderwaterView } from "./UnderwaterView";
import "./edit.css";

interface Options {
  /** The photos an action applies to: the selection, or the focused photo. */
  ids: number[];
  focus: number | null;
  /** Reload the grid after photos were changed. */
  onChanged: () => void;
}

type Open = { kind: "edit" | "underwater"; ids: number[]; start: number; key: number };

export function useEditScreens({ ids, focus, onChanged }: Options) {
  const { notify } = useNotices();
  const [open, setOpen] = useState<Open | null>(null);
  const now = useRef({ ids, focus, onChanged });
  now.current = { ids, focus, onChanged };
  const opened = useRef(0);

  const target = (what: string, key: string): { ids: number[]; start: number } | null => {
    const { ids: sel, focus: f } = now.current;
    const start = f !== null && sel.includes(f) ? f : sel[0];
    if (start === undefined) {
      notify(`Select a photo first, then press ${key} or choose Actions › ${what}.`, "info");
      return null;
    }
    return { ids: sel, start };
  };

  const openEdit = useCallback(() => {
    const t = target("Edit", "E");
    if (t) setOpen({ kind: "edit", ...t, key: ++opened.current });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const openUnderwater = useCallback(() => {
    const t = target("Underwater fix", "U");
    if (t) setOpen({ kind: "underwater", ...t, key: ++opened.current });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** Bring the changed photos' summaries (new thumbnails) and the grid up to date. */
  const finished = useCallback((changed: number[]) => {
    setOpen(null);
    if (!changed.length) return;
    void Promise.all(changed.map((id) => call("filters/get_photo", { photo_id: id }).then((d) => d.summary).catch(() => null))).then((found) =>
      photoStore.put(found.filter((p): p is NonNullable<typeof p> => p !== null)),
    );
    now.current.onChanged();
  }, []);

  const element = open && (
    open.kind === "edit" ? (
      <EditView
        key={open.key}
        ids={open.ids}
        startId={open.start}
        onClose={finished}
        onUnderwater={(id) => setOpen({ kind: "underwater", ids: [id], start: id, key: ++opened.current })}
      />
    ) : (
      <UnderwaterView
        key={open.key}
        ids={open.ids}
        startId={open.start}
        onClose={finished}
        onEditTools={(id, changed) => {
          if (changed.length) now.current.onChanged();
          setOpen({ kind: "edit", ids: open.ids.includes(id) ? open.ids : [id], start: id, key: ++opened.current });
        }}
      />
    )
  );

  const selectionButton = (
    <button className="btn ghost" onClick={openUnderwater} title="Fix the colours of underwater photos">
      <Waves size={14} aria-hidden="true" /> Underwater fix <span className="kbd">U</span>
    </button>
  );

  return { openEdit, openUnderwater, element, selectionButton };
}
