/**
 * The photos of a clicked bubble, beside the map, browsed in place like the grid: as many columns
 * as the panel's width holds at the grid's thumbnail size (two at least, as the boards show),
 * click, Shift+click and Ctrl+click select, the arrow keys move (Shift extends), Ctrl+A selects
 * all, Space or double-click opens the large view, and the large view's Back returns here with
 * the selection and the scroll as they were (the panel stays open behind it). Right-click gives
 * the grid's menu; 0-5, F and X mark the selection as in the grid; D corrects the date, T tags, Enter gives the
 * title and caption (the strip has no right panel, so the Title and caption window), I all file
 * information, Ctrl+P print, as in the grid (CC-071, CC-073).
 */
import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import type { ColourLabel, PhotoSummary } from "../api/types";
import { AddToAlbum } from "../albums/AddToAlbum";
import { call } from "../api/client";
import { CorrectDatesDialog } from "../components/CorrectDates";
import { PhotoMenu } from "../components/Dialogs";
import { TagDialog } from "../components/TagDialog";
import { TitleDialog } from "../components/TitleCaption";
import { FileInfoWindow } from "../components/FileInfoWindow";
import { PrintWindow } from "../components/PrintWindow";
import { PhotoCell } from "../components/PhotoCell";
import { CELL_WIDTH, type GridSize } from "../components/PhotoGrid";
import { useNotices } from "../state/notices";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import { EMPTY_SELECTION, clickSelect, moveFocus, selectMany, targetIds, type Selection } from "../state/selection";
import type { Marks } from "../state/useMarks";
import { tookPrintKey, topWindowOpen } from "../state/keyScope";

const GAP = 6;
const PAD = 10;
const SCROLLBAR = 10;

/** Columns a panel this wide holds at the grid's thumbnail size; two at least (the boards' panel). */
export function panelColumns(panelWidth: number, size: GridSize): number {
  const inner = panelWidth - PAD * 2 - SCROLLBAR;
  return Math.max(2, Math.floor((inner + GAP) / (CELL_WIDTH[size] + GAP)));
}

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

interface Props {
  photos: PhotoSummary[];
  width: number;
  size: GridSize;
  showMarks?: boolean;
  marks: Marks;
  /** Opens the large view on ids at start; back is called with the last photo shown when it closes. */
  onOpenPhotos?: (ids: number[], start: number, back?: (last: number) => void) => void;
  onDeleteMarked?: (ids: number[]) => void;
}

export function MapPhotos({ photos, width, size, showMarks = true, marks, onOpenPhotos, onDeleteMarked }: Props) {
  const { notify, fail } = useNotices();
  /** Tag… is open for these photos. */
  const [tagging, setTagging] = useState<number[] | null>(null);
  const [titling, setTitling] = useState<number[] | null>(null);
  const [info, setInfo] = useState<number[] | null>(null);
  const [printing, setPrinting] = useState<number[] | null>(null);
  /** Photos changed (turned, tagged): their cells show it at once. */
  const refreshPhotos = async (ids: number[]) => {
    const details = await Promise.all(ids.slice(0, 60).map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null)));
    photoStore.put(details.filter((d): d is NonNullable<typeof d> => !!d).map((d) => d.summary));
  };
  usePhotoStoreVersion();
  const [sel, setSel] = useState<Selection>(EMPTY_SELECTION);
  /** Dates changed (Correct date…): the photos' cells show their new dates. */
  const refreshDates = useCallback((ids: number[]) => {
    void Promise.all(ids.slice(0, 60).map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null))).then((ds) =>
      photoStore.put(ds.filter((d): d is NonNullable<typeof d> => !!d).map((d) => d.summary)),
    );
  }, []);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [album, setAlbum] = useState<number[] | null>(null);
  const [dating, setDating] = useState<number[] | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const order = photos.map((p) => p.photo_id);
  const cols = panelColumns(width, size);

  const st = useRef({ sel, order, cols });
  st.current = { sel, order, cols };

  const openLarge = useCallback(
    (id?: number) => {
      const { sel: s, order: all } = st.current;
      const start = id ?? s.focus ?? [...s.ids][0];
      if (start === undefined || start === null) {
        notify("Choose a photo first: click one beside the map, then press Space.");
        return;
      }
      if (!onOpenPhotos) {
        notify("The large view is not joined to the map here.");
        return;
      }
      const ids = s.ids.size > 1 && s.ids.has(start) ? all.filter((x) => s.ids.has(x)) : all;
      onOpenPhotos(ids, Math.max(0, ids.indexOf(start)), (last) =>
        setSel((cur) => (cur.ids.size > 1 ? { ...cur, focus: last } : { ids: new Set([last]), anchor: last, focus: last })),
      );
    },
    [notify, onOpenPhotos],
  );

  // The grid's keys, while no window, menu or the large view is over the map and the key is not
  // meant for the map itself (its own arrow keys pan) or the divider.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.defaultPrevented || isTyping(t) || topWindowOpen() || document.querySelector(".modal-back, .popover, .large-view, .al-pop-back")) return;
      if (t?.closest?.(".map-canvas, .map-divider")) return;
      const { sel: s, order: all, cols: c } = st.current;
      const ctrl = e.ctrlKey || e.metaKey;
      const ids = targetIds(s);
      let handled = true;
      if (ctrl && (e.key === "a" || e.key === "A")) setSel(selectMany(all));
      else if (ctrl && !e.shiftKey && (e.key === "p" || e.key === "P") && ids.length) {
        tookPrintKey(e);
        setPrinting(ids);
      }
      else if (ctrl) handled = false;
      else if (e.key === "ArrowRight") setSel((x) => moveFocus(x, all, 1, e.shiftKey));
      else if (e.key === "ArrowLeft") setSel((x) => moveFocus(x, all, -1, e.shiftKey));
      else if (e.key === "ArrowDown") setSel((x) => moveFocus(x, all, c, e.shiftKey));
      else if (e.key === "ArrowUp") setSel((x) => moveFocus(x, all, -c, e.shiftKey));
      else if (e.key === " " && t?.tagName !== "BUTTON") openLarge();
      else if (/^[0-5]$/.test(e.key) && ids.length) void marks.setRating(ids, Number(e.key));
      else if ((e.key === "f" || e.key === "F") && ids.length) void marks.toggleFavourite(ids);
      else if ((e.key === "x" || e.key === "X") && ids.length) void marks.toggleRedX(ids);
      else if ((e.key === "d" || e.key === "D") && ids.length) setDating(ids);
      else if ((e.key === "t" || e.key === "T") && ids.length) setTagging(ids);
      else if ((e.key === "i" || e.key === "I") && ids.length) setInfo(ids);
      else if (e.key === "Enter" && !e.shiftKey && ids.length && !t?.closest?.("button, a")) setTitling(ids);
      else handled = false;
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openLarge, marks]);

  // Keep the focused photo in view (arrow keys).
  useEffect(() => {
    if (sel.focus === null) return;
    const el = box.current?.querySelector(`[data-photo-id="${sel.focus}"]`) as HTMLElement | null;
    el?.scrollIntoView?.({ block: "nearest" });
  }, [sel.focus]);

  const onClick = useCallback((id: number, e: MouseEvent) => {
    setSel((s) => clickSelect(s, id, st.current.order, { shift: e.shiftKey, ctrl: e.ctrlKey || e.metaKey }));
  }, []);

  const ctxIds = targetIds(sel);
  return (
    <>
      <div
        ref={box}
        className="map-thumbs"
        role="grid"
        aria-label="Photos here"
        aria-colcount={cols}
        style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}
      >
        {photos.map((p) => (
          <div key={p.photo_id} className="map-thumb">
            <PhotoCell
              photo={photoStore.get(p.photo_id) ?? p}
              photoId={p.photo_id}
              size={size}
              selected={sel.ids.has(p.photo_id)}
              focused={sel.focus === p.photo_id}
              showMarks={showMarks}
              onClick={onClick}
              onDoubleClick={(id) => openLarge(id)}
              onContextMenu={(id, e) => {
                e.preventDefault();
                if (!sel.ids.has(id)) setSel(clickSelect(sel, id, order));
                setMenu({ x: e.clientX, y: e.clientY });
              }}
            />
          </div>
        ))}
      </div>
      {menu && (
        <PhotoMenu
          x={menu.x}
          y={menu.y}
          count={ctxIds.length}
          photoId={ctxIds.length === 1 ? ctxIds[0] : null}
          onClose={() => setMenu(null)}
          actions={{
            setRating: (n) => void marks.setRating(ctxIds, n),
            setColour: (c: ColourLabel | null) => void marks.setColour(ctxIds, c),
            favourite: () => void marks.toggleFavourite(ctxIds),
            redX: () => void marks.toggleRedX(ctxIds),
            openLarge: () => openLarge(ctxIds[0]),
            addToAlbum: () => setAlbum(ctxIds),
            deleteMarked: () =>
              onDeleteMarked ? onDeleteMarked(ctxIds) : notify("Trash opens from the photo grid: right-click a photo › Delete marked photos…"),
            notBuilt: (what) => notify(`${what} is not built in the screens yet.`),
            correctDate: () => setDating(ctxIds),
            rotate: () =>
              void call("edits/update_orientation", { photo_ids: ctxIds, quarter_turns: 1 }).then(
                () => void refreshPhotos(ctxIds),
                (e) => fail(e, "Rotate"),
              ),
            tag: () => setTagging(ctxIds),
            titleCaption: () => setTitling(ctxIds),
            fileInfo: () => setInfo(ctxIds),
            print: () => setPrinting(ctxIds),
            deselect: () => setSel(EMPTY_SELECTION),
          }}
        />
      )}
      {dating && <CorrectDatesDialog ids={dating} onClose={() => setDating(null)} onChanged={refreshDates} />}
      {tagging && <TagDialog ids={tagging} onClose={() => setTagging(null)} onDone={(ids) => void refreshPhotos(ids)} />}
      {titling && <TitleDialog ids={titling} onClose={() => setTitling(null)} onDone={(ids) => void refreshPhotos(ids)} />}
      {info && <FileInfoWindow ids={info} onClose={() => setInfo(null)} />}
      {printing && <PrintWindow ids={printing} onClose={() => setPrinting(null)} />}
      {album && <AddToAlbum ids={album} onClose={() => setAlbum(null)} onDone={() => undefined} />}
    </>
  );
}
