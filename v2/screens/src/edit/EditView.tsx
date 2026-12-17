/**
 * The Edit view (Spec 7, Edit view; key E, Actions › Edit): one side panel with Quick Fix, Auto
 * Enhance, crop, turn, red-eye, straighten with Straighten for me, brightness, contrast and
 * saturation, and the Underwater fix. The picture is drawn by the engine as sliders move; letting
 * go saves the change (there is no Save button). Every change is listed with its own remove
 * button; Back to the original removes them all. The original file is never changed.
 */
import { ChevronLeft, ChevronRight, Crop as CropIcon, Eye, Redo2, RotateCcw, RotateCw, Ruler, Sparkles, Undo2, WandSparkles, Waves } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import { call, photoImage } from "../api/client";
import type { BatchResult, EditKind, EditList } from "../api/types";
import { usePhotoSummaries } from "../import/engine";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { ChangesBox, type ChangeLine } from "./ChangesBox";
import { changeWords, editWords, isNeutral, liveLook, proposed, signed, turnCrop } from "./engine";
import { FitPicture, stageSize, useRoom, ZoomButtons, zoomStep } from "./Stage";
import { Slider } from "./Slider";
import { REST_MS, usePreview } from "./usePreview";
import { BackToPhotos } from "../components/BackToPhotos";

type Look = "edited" | "original" | "side";
type Shape = "free" | "as_taken" | "square" | "4:3" | "3:2" | "7:5" | "16:9";

interface Crop {
  shape: Shape;
  orientation: "wide" | "tall";
  left: number;
  top: number;
  right: number;
  bottom: number;
}

const SHAPES: { shape: Shape; label: string; ratio: number | null }[] = [
  { shape: "free", label: "Free", ratio: null },
  { shape: "as_taken", label: "As taken", ratio: null },
  { shape: "square", label: "Square", ratio: 1 },
  { shape: "4:3", label: "4 : 3", ratio: 4 / 3 },
  { shape: "3:2", label: "3 : 2", ratio: 3 / 2 },
  { shape: "7:5", label: "7 : 5", ratio: 7 / 5 },
  { shape: "16:9", label: "16 : 9", ratio: 16 / 9 },
];

const FULL: Crop = { shape: "free", orientation: "wide", left: 0, top: 0, right: 1, bottom: 1 };
const LIGHT: { kind: EditKind; label: string }[] = [
  { kind: "brightness", label: "Brightness" },
  { kind: "contrast", label: "Contrast" },
  { kind: "saturation", label: "Saturation" },
];
const TURN_WORDS = ["", "Right", "Upside down", "Left"];

/** Width ÷ height of the crop, as fractions of the picture; null when free. */
function fractionRatio(c: Crop, size: { w: number; h: number }): number | null {
  if (c.shape === "free") return null;
  if (c.shape === "as_taken") return 1;
  const r = SHAPES.find((s) => s.shape === c.shape)!.ratio!;
  const px = c.orientation === "tall" ? 1 / r : r;
  return (px * size.h) / size.w;
}

/** The largest crop of this shape, in the middle. */
function fitShape(c: Crop, size: { w: number; h: number }): Crop {
  const f = fractionRatio(c, size);
  if (f === null) return { ...c, left: 0, top: 0, right: 1, bottom: 1 };
  let w = 1;
  let h = 1 / f;
  if (h > 1) {
    h = 1;
    w = f;
  }
  return { ...c, left: (1 - w) / 2, right: (1 + w) / 2, top: (1 - h) / 2, bottom: (1 + h) / 2 };
}

const round = (n: number) => Math.round(n * 10000) / 10000;
const clamp = (n: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, n));

interface Props {
  ids: number[];
  startId: number;
  onClose: (changed: number[]) => void;
  onUnderwater: (photoId: number) => void;
}

export function EditView({ ids, startId, onClose, onUnderwater }: Props) {
  const { notify } = useNotices();
  const [index, setIndex] = useState(Math.max(0, ids.indexOf(startId)));
  const photoId = ids[index] ?? startId;
  const [list, setList] = useState<EditList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Partial<Record<EditKind, Record<string, unknown>>>>({});
  const [look, setLook] = useState<Look>("edited");
  const [crop, setCrop] = useState<Crop | null>(null);
  const [redEyeClicks, setRedEyeClicks] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [size, setSize] = useState({ w: 4, h: 3 });
  const [zoom, setZoom] = useState(1);
  const [title, setTitle] = useState<string | null>(null);
  const changed = useRef(new Set<number>());
  const frame = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const room = useRoom(stage);
  const busySaid = useRef(0);
  usePhotoSummaries(ids);
  const summary = photoStore.get(photoId);

  const load = useCallback(async () => {
    try {
      setList(await call("edits/get_edits", { photo_id: photoId }));
      setLoadError(null);
    } catch (e) {
      setList(null);
      setLoadError(editWords(e));
    }
  }, [photoId]);

  useEffect(() => {
    setList(null);
    setDraft({});
    setCrop(null);
    setRedEyeClicks(false);
    setZoom(1);
    void load();
  }, [load]);

  // The photo's title, when it has one, names it in the top bar (board EditView: "Edit Boat home").
  useEffect(() => {
    let live = true;
    setTitle(null);
    call("filters/get_photo", { photo_id: photoId })
      .then((d) => live && setTitle(d.title?.trim() || null))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [photoId]);

  const edits = useMemo(() => list?.edits ?? [], [list]);
  const find = (kind: EditKind) => edits.find((e) => e.kind === kind);

  const shownList = useMemo(() => (list ? proposed(edits, draft, crop ? ["crop"] : []) : null), [list, edits, draft, crop]);
  // A slider moving: the engine is asked once it rests; the picture on screen shows the move meanwhile.
  // The quarter turns are not in the list, so they name the picture too (a turn must draw it again).
  const moving = Object.values(draft).some(Boolean);
  const drawAt = { revision: list?.quarter_turns ?? 0, size: stageSize(room) };
  const edited = usePreview(look === "original" ? null : photoId, shownList, { ...drawAt, delay: moving ? REST_MS : 0 });
  const original = usePreview(look === "edited" ? null : photoId, list ? [] : null, drawAt);

  /** Run one change, then show the photo's list as it now is. */
  const change = useCallback(
    async (doing: string, run: () => Promise<EditList | BatchResult | unknown>) => {
      setBusy(doing);
      try {
        const out = await run();
        const failed = (out as BatchResult | null)?.failed;
        if (failed?.length) notify(`${doing}: ${failed[0].reason}`, "error");
        changed.current.add(photoId);
        if (out && typeof out === "object" && "edits" in out) setList(out as EditList);
        else await load();
        // the new thumbnail at once, in the strip below and in the grid and large view behind
        void call("filters/get_photo", { photo_id: photoId })
          .then((d) => d.summary && photoStore.put([d.summary]))
          .catch(() => undefined);
      } catch (e) {
        notify(`${doing}: ${editWords(e)}`, "error");
        await load();
      } finally {
        setBusy(null);
        setDraft({});
      }
    },
    [photoId, load, notify],
  );

  /** Save one instruction's settings: add it, change it, or take it off when it is back at zero. */
  const save = useCallback(
    (kind: EditKind, params: Record<string, unknown>, label: string) => {
      const now = edits.find((e) => e.kind === kind);
      if (now && JSON.stringify({ ...now.params, ...params }) === JSON.stringify(now.params)) {
        setDraft((d) => ({ ...d, [kind]: undefined }));
        return;
      }
      if (!now && isNeutral(kind, params)) {
        setDraft((d) => ({ ...d, [kind]: undefined }));
        return;
      }
      if (now && isNeutral(kind, params)) void change(label, () => call("edits/remove_edit", { photo_id: photoId, edit_id: now.edit_id }));
      else if (now) void change(label, () => call("edits/update_edit", { photo_id: photoId, edit_id: now.edit_id, params }));
      else void change(label, () => call("edits/add_edit", { photo_ids: [photoId], edit: { kind, params } }));
    },
    [edits, change, photoId],
  );

  const amount = (kind: EditKind): number => Number((draft[kind] ?? find(kind)?.params ?? {}).amount ?? 0);
  const angle = Number((draft.straighten ?? find("straighten")?.params ?? {}).angle ?? 0);

  const isVideo = summary?.media_kind === "video";
  const guard = (): boolean => {
    if (isVideo) {
      notify("Videos cannot be edited; only photos can.", "info");
      return false;
    }
    if (!list) {
      notify(loadError ?? "The photo's changes are still loading. Try again in a moment.", "info");
      return false;
    }
    if (busy) {
      // said once, not for every step of a slider moved while a change is saved
      if (Date.now() - busySaid.current > 3000) notify(`Still saving: ${busy}. Try again in a moment.`, "info");
      busySaid.current = Date.now();
      return false;
    }
    return true;
  };

  const quickFix = () => guard() && void change("Quick Fix", () => call("edits/add_edit", { photo_ids: [photoId], edit: { kind: "quick_fix", params: {} } }));
  const autoEnhance = () => guard() && void change("Auto Enhance", () => call("edits/add_edit", { photo_ids: [photoId], edit: { kind: "auto_enhance", params: {} } }));
  const turn = (q: number) => {
    if (!guard()) return;
    // the crop being drawn turns with the photo (the engine turns a saved one)
    setCrop((c) => (c ? turnCrop(c, q) : c));
    void change("Turn", () => call("edits/update_orientation", { photo_ids: [photoId], quarter_turns: q }));
  };
  const straightenForMe = async () => {
    if (!guard()) return;
    setBusy("Straighten for me");
    try {
      const a = await call("edits/get_straighten_angle", { photo_id: photoId });
      setBusy(null);
      if (!a.confident) {
        notify("No clear horizon or edge was found in this photo. Use the Straighten slider instead.", "info");
        return;
      }
      if (a.angle === 0) {
        notify("This photo already looks level.", "done");
        return;
      }
      save("straighten", { angle: a.angle }, "Straighten for me");
    } catch (e) {
      setBusy(null);
      notify(`Straighten for me: ${editWords(e)}`, "error");
    }
  };
  const redEye = async () => {
    if (!guard()) return;
    setBusy("Red-eye");
    try {
      const found = await call("edits/find_red_eyes", { photo_id: photoId });
      setBusy(null);
      if (!found.items.length) {
        setRedEyeClicks(true);
        notify("No red eyes were found. Click on a red eye in the photo to fix it.", "info");
        return;
      }
      const eyes = found.items.map((e) => ({ x: e.x, y: e.y, radius: e.radius }));
      addEyes(eyes, `Red-eye: ${eyes.length} eye${eyes.length === 1 ? "" : "s"} fixed`);
      setRedEyeClicks(true);
      notify(`${eyes.length} red eye${eyes.length === 1 ? "" : "s"} fixed. Click on any red eye that was missed.`, "done");
    } catch (e) {
      setBusy(null);
      notify(`Red-eye: ${editWords(e)}`, "error");
    }
  };
  const addEyes = (eyes: { x: number; y: number; radius: number }[], label: string) => {
    const now = edits.find((e) => e.kind === "red_eye");
    const all = [...((now?.params.eyes as typeof eyes | undefined) ?? []), ...eyes];
    save("red_eye", { eyes: all }, label);
  };

  const startCrop = () => {
    if (!guard()) return;
    const now = find("crop");
    setRedEyeClicks(false);
    setCrop(now ? ({ ...FULL, ...now.params } as Crop) : FULL);
  };
  const useCrop = () => {
    if (!crop) return;
    const { shape, orientation, left, top, right, bottom } = crop;
    const full = left <= 0.0001 && top <= 0.0001 && right >= 0.9999 && bottom >= 0.9999;
    const now = find("crop");
    setCrop(null);
    if (full) {
      if (now) void change("Crop", () => call("edits/remove_edit", { photo_id: photoId, edit_id: now.edit_id }));
      else notify("The crop takes in the whole photo, so nothing was cropped. Drag the corners in first.", "info");
      return;
    }
    save("crop", { shape, orientation, left: round(left), top: round(top), right: round(right), bottom: round(bottom) }, "Crop");
  };

  const undo = useCallback(async () => {
    if (list && !list.can_undo) {
      notify("Nothing to undo on this photo.", "info");
      return;
    }
    await change("Undo", () => call("edits/undo_edit", { photo_id: photoId }));
  }, [list, change, photoId, notify]);
  const redo = useCallback(async () => {
    if (list && !list.can_redo) {
      notify("Nothing to redo on this photo.", "info");
      return;
    }
    await change("Redo", () => call("edits/restore_edit", { photo_id: photoId }));
  }, [list, change, photoId, notify]);
  const backToOriginal = () => {
    if (!guard()) return;
    if (!edits.length && !list?.quarter_turns) {
      notify("This photo has no changes; it already shows the original.", "info");
      return;
    }
    void change("Back to the original", () => call("edits/delete_edits", { photo_ids: [photoId] })).then(() =>
      notify("Back to the original. Undo brings your changes back.", "done", { label: "Undo", run: () => void undo() }),
    );
  };

  const go = (step: number) => {
    const next = index + step;
    if (next < 0 || next >= ids.length) {
      notify(ids.length === 1 ? "Only this photo is open. Select more photos in the grid to edit them one after another." : step < 0 ? "This is the first photo." : "This is the last photo.", "info");
      return;
    }
    setIndex(next);
  };
  const close = () => onClose([...changed.current]);
  const toUnderwater = () => {
    if (isVideo) {
      notify("Videos cannot have the underwater fix.", "info");
      return;
    }
    onUnderwater(photoId);
  };

  // Keys: captured so Photo Review's own keys wait while the edit view is open.
  const onZoom = (dir: 1 | -1 | 0) => setZoom((z) => zoomStep(z, dir));
  const keys = useRef({ close, go, undo, redo, quickFix, turn, startCrop, useCrop, straightenForMe, toUnderwater, crop, redEyeClicks, onZoom });
  keys.current = { close, go, undo, redo, quickFix, turn, startCrop, useCrop, straightenForMe, toUnderwater, crop, redEyeClicks, onZoom };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (document.querySelector(".uw-view")) return; // the underwater fix opened from here has the keys
      e.stopImmediatePropagation();
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
      const k = keys.current;
      const ctrl = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      let handled = true;
      if (ctrl && key === "z" && !e.shiftKey) void k.undo();
      else if (ctrl && (key === "y" || (key === "z" && e.shiftKey))) void k.redo();
      else if (ctrl && (key === "+" || key === "=")) k.onZoom(1);
      else if (ctrl && (key === "-" || key === "_")) k.onZoom(-1);
      else if (ctrl && key === "0") k.onZoom(0);
      else if (ctrl) handled = false;
      else if (e.key === "Escape") {
        if (k.crop) setCrop(null);
        else if (k.redEyeClicks) setRedEyeClicks(false);
        else k.close();
      } else if (e.key === "Enter" && k.crop) k.useCrop();
      else if (e.key === "ArrowLeft") k.go(-1);
      else if (e.key === "ArrowRight") k.go(1);
      else if (key === "q") k.quickFix();
      else if (key === "r") k.turn(1);
      else if (key === "c") k.startCrop();
      else if (key === "s") void k.straightenForMe();
      else if (key === "u") k.toUnderwater();
      else handled = false;
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // --- crop corners -------------------------------------------------------------------------
  const drag = useRef<{ corner: string; start: Crop; x: number; y: number } | null>(null);
  const at = (e: ReactPointerEvent) => {
    const r = frame.current?.getBoundingClientRect();
    if (!r || !r.width || !r.height) return { x: 0, y: 0 };
    return { x: clamp((e.clientX - r.left) / r.width), y: clamp((e.clientY - r.top) / r.height) };
  };
  const onCropDown = (corner: string) => (e: ReactPointerEvent) => {
    if (!crop) return;
    e.stopPropagation();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    const p = at(e);
    drag.current = { corner, start: crop, x: p.x, y: p.y };
  };
  const onCropMove = (e: ReactPointerEvent) => {
    const d = drag.current;
    if (!d || !crop) return;
    const p = at(e);
    const s = d.start;
    if (d.corner === "move") {
      const w = s.right - s.left;
      const h = s.bottom - s.top;
      const left = clamp(s.left + p.x - d.x, 0, 1 - w);
      const top = clamp(s.top + p.y - d.y, 0, 1 - h);
      setCrop({ ...s, left, top, right: left + w, bottom: top + h });
      return;
    }
    const ox = d.corner.includes("l") ? s.right : s.left; // the corner that stays put
    const oy = d.corner.includes("t") ? s.bottom : s.top;
    let w = Math.max(0.02, Math.abs(p.x - ox));
    let h = Math.max(0.02, Math.abs(p.y - oy));
    const f = fractionRatio(s, size);
    if (f !== null) {
      h = w / f;
      const roomX = d.corner.includes("l") ? ox : 1 - ox;
      const roomY = d.corner.includes("t") ? oy : 1 - oy;
      if (h > roomY) {
        h = roomY;
        w = h * f;
      }
      if (w > roomX) {
        w = roomX;
        h = w / f;
      }
    }
    const left = d.corner.includes("l") ? ox - w : ox;
    const top = d.corner.includes("t") ? oy - h : oy;
    setCrop({ ...s, left: clamp(left), top: clamp(top), right: clamp(left + w), bottom: clamp(top + h) });
  };
  const onCropUp = () => {
    drag.current = null;
  };

  const onPictureClick = (e: ReactMouseEvent) => {
    if (!redEyeClicks || crop || look !== "edited") return;
    const r = frame.current?.getBoundingClientRect();
    if (!r || !r.width) return;
    addEyes([{ x: round((e.clientX - r.left) / r.width), y: round((e.clientY - r.top) / r.height), radius: 0.02 }], "Red-eye");
  };

  // --- what is shown ------------------------------------------------------------------------
  const name = summary?.file_name ?? `photo ${photoId}`;
  const picture = (which: "edited" | "original") => {
    const st = which === "edited" ? edited : original;
    if (isVideo) return <div className="ed-message">Videos cannot be edited; only photos can.</div>;
    if (loadError) return <div className="ed-message error">This photo could not be opened: {loadError}</div>;
    if (st.error && !st.picture) return <div className="ed-message error">The picture could not be drawn: {st.error}</div>;
    if (!st.picture) return <div className="ed-message">Drawing the photo…</div>;
    const mine = which === "edited";
    const live = mine && moving && shownList ? liveLook(st.picture.edits, shownList, size) : undefined;
    return (
      <FitPicture
        src={st.picture.url}
        alt={mine ? `${name}, edited` : `${name}, original`}
        zoom={zoom}
        label={look === "side" ? (mine ? "Edited" : "Original") : undefined}
        frameRef={mine ? frame : undefined}
        frameClass={redEyeClicks && mine ? "clicking" : ""}
        onClick={mine ? onPictureClick : undefined}
        onPointerMove={mine ? onCropMove : undefined}
        onPointerUp={mine ? onCropUp : undefined}
        onSize={mine ? setSize : undefined}
        pan={!(mine && (crop || redEyeClicks))}
        imgStyle={live}
      >
        {mine && draft.straighten && !crop && (
          <div className="ed-guide" aria-hidden="true">
            <span className="ed-third v1" />
            <span className="ed-third v2" />
            <span className="ed-third h1" />
            <span className="ed-third h2" />
          </div>
        )}
        {mine && crop && (
          <div
            className="ed-crop"
            style={{ left: `${crop.left * 100}%`, top: `${crop.top * 100}%`, width: `${(crop.right - crop.left) * 100}%`, height: `${(crop.bottom - crop.top) * 100}%` }}
            onPointerDown={onCropDown("move")}
          >
            <span className="ed-third v1" />
            <span className="ed-third v2" />
            <span className="ed-third h1" />
            <span className="ed-third h2" />
            {["tl", "tr", "bl", "br"].map((c) => (
              <span key={c} className={`ed-corner ${c}`} onPointerDown={onCropDown(c)} />
            ))}
          </div>
        )}
        {st.drawing && <span className="ed-drawing">Drawing…</span>}
        {st.error && st.picture && <span className="ed-drawing error">{st.error}</span>}
      </FitPicture>
    );
  };

  const changes: ChangeLine[] = [
    ...edits.map((e) => {
      const w = changeWords(e);
      return { key: `e${e.edit_id}`, ...w, remove: () => guard() && void change(`Remove ${w.label}`, () => call("edits/remove_edit", { photo_id: photoId, edit_id: e.edit_id })) };
    }),
    ...(list?.quarter_turns
      ? [{ key: "turn", label: "Turned", detail: TURN_WORDS[list.quarter_turns], remove: () => turn((4 - list.quarter_turns) % 4) }]
      : []),
  ];

  return (
    <div className="ed-view" role="dialog" aria-label="Edit view">
      <header className="ed-top">
        <BackToPhotos onBack={close} escHint />
        <strong className="ed-title">Edit {title ?? name}</strong>
        <span className="muted">
          {index + 1} of {ids.length}
        </span>
        <span className="ed-spacer" />
        <button className="btn" onClick={() => void undo()} title="Undo the last change (Ctrl+Z)">
          <Undo2 size={14} aria-hidden="true" /> Undo
        </button>
        <button className="btn" onClick={() => void redo()} title="Redo (Ctrl+Y)">
          <Redo2 size={14} aria-hidden="true" /> Redo
        </button>
        <ZoomButtons zoom={zoom} onZoom={onZoom} />
        <div className="seg" role="group" aria-label="Show">
          {(["edited", "original", "side"] as Look[]).map((l) => (
            <button key={l} className={look === l ? "on" : ""} aria-pressed={look === l} onClick={() => setLook(l)}>
              {l === "edited" ? "Edited" : l === "original" ? "Original" : "Side by side"}
            </button>
          ))}
        </div>
      </header>
      <div className="ed-main">
        <div className="ed-stage" ref={stage}>
          <button className="ed-arrow left" aria-label="Previous photo" onClick={() => go(-1)}>
            <ChevronLeft size={20} aria-hidden="true" />
          </button>
          {look === "side" ? (
            <div className="ed-side">
              <div className="ed-side-cell">{picture("original")}</div>
              <div className="ed-side-cell">{picture("edited")}</div>
            </div>
          ) : (
            picture(look)
          )}
          <button className="ed-arrow right" aria-label="Next photo" onClick={() => go(1)}>
            <ChevronRight size={20} aria-hidden="true" />
          </button>
        </div>
        <aside className="ed-panel">
          {crop ? (
            <div className="box">
              <div className="box-head">
                <span className="box-title ed-box-title">Crop</span>
              </div>
              <div className="box-body ed-col">
                <p className="ed-hint">Drag a corner, or drag the middle to move it.</p>
                <div className="ed-shapes">
                  {SHAPES.map((s) => (
                    <button key={s.shape} className={`btn${crop.shape === s.shape ? " on" : ""}`} aria-pressed={crop.shape === s.shape} onClick={() => setCrop(fitShape({ ...crop, shape: s.shape }, size))}>
                      {s.label}
                    </button>
                  ))}
                </div>
                <button
                  className="link ed-back"
                  onClick={() => {
                    if (crop.shape === "free" || crop.shape === "as_taken" || crop.shape === "square") {
                      notify("Tall or wide is for the 4 : 3, 3 : 2, 7 : 5 and 16 : 9 shapes. Pick one of those first.", "info");
                      return;
                    }
                    setCrop(fitShape({ ...crop, orientation: crop.orientation === "wide" ? "tall" : "wide" }, size));
                  }}
                >
                  {crop.orientation === "wide" ? "Make it tall" : "Make it wide"}
                </button>
                <div className="ed-pair">
                  <button className="btn primary" onClick={useCrop}>
                    Crop <span className="kbd">Enter</span>
                  </button>
                  <button className="btn" onClick={() => setCrop(null)}>
                    Cancel
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <>
              <button className="ed-quick" onClick={quickFix}>
                <WandSparkles size={18} aria-hidden="true" className="ed-quick-icon" />
                <span className="ed-quick-words">
                  <strong>Quick Fix</strong>
                  <span className="ed-hint">Levels, contrast and colour</span>
                </span>
                <span className="kbd">Q</span>
              </button>
              <div className="ed-tools">
                <button className="btn" onClick={startCrop}>
                  <CropIcon size={14} aria-hidden="true" /> Crop <span className="kbd">C</span>
                </button>
                <button className="btn" onClick={() => turn(1)}>
                  <RotateCw size={14} aria-hidden="true" /> Turn <span className="kbd">R</span>
                </button>
                <button className={`btn${redEyeClicks ? " on" : ""}`} onClick={() => void redEye()}>
                  <Eye size={14} aria-hidden="true" /> Red-eye
                </button>
                <button className="btn" onClick={autoEnhance} title="Auto Enhance: light and colour">
                  <Sparkles size={14} aria-hidden="true" /> Enhance
                </button>
                <button className="btn" onClick={() => turn(3)}>
                  <RotateCcw size={14} aria-hidden="true" /> Turn left
                </button>
                <button className="btn" onClick={toUnderwater} title="Underwater fix (U)">
                  <Waves size={14} aria-hidden="true" /> Underwater
                </button>
              </div>
              {redEyeClicks && (
                <p className="ed-hint ed-note">
                  Click on a red eye in the photo to fix it.{" "}
                  <button className="link" onClick={() => setRedEyeClicks(false)}>
                    Stop
                  </button>
                </p>
              )}
              <div className="box">
                <div className="box-head">
                  <span className="box-title ed-box-title">Straighten</span>
                </div>
                <div className="box-body ed-col">
                  <Slider
                    label="Angle"
                    value={angle}
                    min={-45}
                    max={45}
                    step={0.5}
                    standard={0}
                    words={(v) => signed(v, "°")}
                    onMove={(v) => {
                      if (guard()) setDraft((d) => ({ ...d, straighten: { angle: v } }));
                    }}
                    onSave={(v) => list && save("straighten", { angle: v }, "Straighten")}
                  />
                  <button className="btn wide ed-left" onClick={() => void straightenForMe()}>
                    <Ruler size={14} aria-hidden="true" /> <span className="ed-grow">Straighten for me</span> <span className="kbd">S</span>
                  </button>
                </div>
              </div>
              <div className="box">
                <div className="box-head">
                  <span className="box-title ed-box-title">Light and colour</span>
                </div>
                <div className="box-body ed-col">
                  {LIGHT.map(({ kind, label }) => (
                    <Slider
                      key={kind}
                      label={label}
                      value={amount(kind)}
                      min={-100}
                      max={100}
                      standard={0}
                      words={(v) => signed(v)}
                      onMove={(v) => {
                        if (guard()) setDraft((d) => ({ ...d, [kind]: { amount: v } }));
                      }}
                      onSave={(v) => list && save(kind, { amount: v }, label)}
                    />
                  ))}
                </div>
              </div>
            </>
          )}
          <ChangesBox changes={changes} onBackToOriginal={backToOriginal} />
          <p className="ed-hint">{busy ? `Saving: ${busy}…` : "Changes are saved as you make them. Your original photo is never altered."}</p>
        </aside>
      </div>
      {ids.length > 1 && (
        <footer className="ed-strip">
          {ids.map((id, i) => {
            const p = photoStore.get(id);
            return (
              <button key={id} className={`ed-thumb${i === index ? " on" : ""}`} aria-label={p?.file_name ?? `Photo ${id}`} onClick={() => setIndex(i)}>
                {p && <img src={photoImage(p, "small")} alt="" />}
              </button>
            );
          })}
        </footer>
      )}
    </div>
  );
}
