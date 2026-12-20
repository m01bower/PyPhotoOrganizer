/**
 * The Edit view (Spec 7, Edit view; key E, Actions › Edit): one side panel with Quick Fix, Auto
 * Enhance, crop, turn, red-eye, straighten with Straighten for me, brightness, contrast and
 * saturation, and the Underwater fix. Crop for me (Shift+C) opens the crop tool on the engine's
 * suggested crops (a print found lying on a desk, a table, carpet or a scanner, drawn with its
 * outline; the subject well framed; the corners a straighten leaves), one after another; Crop saves
 * the one shown, as it was moved. When nothing is found it says so and the crop tool stays open on
 * the whole photo, to crop by hand.
 * The crop box has corners and sides to drag (cropBox.ts), a loupe magnifying the point dragged
 * from the full-size picture, arrow-key nudges of the handle grabbed last, and works zoomed in
 * (Ctrl + wheel to zoom; Space + drag, the middle button, or a drag outside the box moves a
 * zoomed photo; at Fit they say to zoom in first). The picture is drawn by the engine as sliders move; letting
 * go saves the change (there is no Save button). Every change is listed with its own remove
 * button; Back to the original removes them all. The original file is never changed.
 */
import type { EditSession } from "./editUndo";
import { ChevronLeft, ChevronRight, Crop as CropIcon, Eye, Focus, Frame, LoaderCircle, Redo2, RotateCcw, RotateCw, Ruler, ScanSearch, Sparkles, Undo2, WandSparkles, Waves } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import { ApiCallError, call, photoImage } from "../api/client";
import type { BatchResult, CropSuggestion, EditKind, EditList } from "../api/types";
import { usePhotoSummaries } from "../import/engine";
import { useNotices } from "../state/notices";
import { pageZoom } from "../state/pageZoom";
import { photoStore } from "../state/photoStore";
import { ChangesBox, type ChangeLine } from "./ChangesBox";
import { CORNERS, dragBox, dragQuad, HANDLE_WORDS, isQuad, loupePlace, nudgeBox, QUAD_HANDLES, QUAD_WORDS, quadBounds, SIDES, type Handle, type QuadHandle } from "./cropBox";
import { angleWords, inShape, outlineOnPicture, pictureToPhoto, printNotes, RATIO_OF, ranked, saveCropAfterStraighten, saveSquared, useCornersOffer } from "./cropForMe";
import { changeWords, editWords, isNeutral, liveLook, proposed, signed, turnCrop } from "./engine";
import { FitPicture, stageSize, useRoom, ZoomButtons, zoomStep } from "./Stage";
import { Slider } from "./Slider";
import { StraightenHelpButton, StraightenNote, useStraightenNote } from "./StraightenNote";
import { REST_MS, usePreview } from "./usePreview";
import { BackToPhotos } from "../components/BackToPhotos";
import { windowOver } from "../state/keyScope";
import { CloseButton } from "../components/CloseButton";

type Look = "edited" | "original" | "side";
type Shape = "free" | "as_taken" | "square" | "4:3" | "3:2" | "7:5" | "16:9";

interface Crop {
  shape: Shape;
  orientation: "wide" | "tall";
  left: number;
  top: number;
  right: number;
  bottom: number;
  /** A perspective crop (CC-049): the print's corners, [x, y] fractions of the picture, top left first, clockwise. */
  corners?: number[][];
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
const KIND_ICON = { border: ScanSearch, framing: Focus, corners: Frame } as const;

/** Crop for me's suggestions in the crop tool: the one shown, and whether its box was moved. */
interface Suggested {
  list: CropSuggestion[];
  notes: string[];
  at: number;
  moved: boolean;
  /** Crop for me found nothing at all: the crop tool is open on the whole photo, to crop by hand. */
  nothing?: boolean;
}

/** One suggestion's words: its reason, its shape ("as taken", "3 : 2 wide"), and any straighten it brings. */
function suggestionWords(s: CropSuggestion): string {
  const c = s.crop;
  const shape = c.shape === "free" ? "" : c.shape === "as_taken" ? "as taken" : c.shape === "square" ? "square" : `${c.shape.replace(":", " : ")} ${c.orientation}`;
  const turn = s.angle !== null && s.angle !== 0 && !/squares/.test(s.reason) ? `, straightened ${angleWords(s.angle)}` : "";
  return `${s.reason}${turn}${shape ? ` (${shape})` : ""}`;
}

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

/** Where the note about the print found sits: just above its outline, or below it when there is no room above. */
function outlineNoteAt(points: { x: number; y: number }[]): CSSProperties {
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const left = `${clamp(Math.min(...xs), 0.01, 0.6) * 100}%`;
  const top = Math.min(...ys);
  const bottom = Math.max(...ys);
  if (top > 0.1) return { left, bottom: `${(1 - top) * 100 + 1}%` };
  if (bottom < 0.9) return { left, top: `${bottom * 100 + 1}%` };
  return { left, top: "2%" };
}

const round = (n: number) => Math.round(n * 10000) / 10000;

/** A perspective crop with these corners: its edges are the corners' bounds, as the engine keeps them. */
function squaredCrop(c: Crop, corners: number[][]): Crop {
  return { ...c, shape: "free", corners, ...quadBounds(corners) };
}
const clamp = (n: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, n));

interface Props {
  /** Opens with this tool chosen (the tool bar under the photos). */
  tool?: EditTool;
  ids: number[];
  startId: number;
  /** The photos changed, and the photo last shown (the grid goes back to it). */
  onClose: (changed: number[], last: number) => void;
  onUnderwater: (photoId: number) => void;
  /** What this visit changes, for its one step in the app's Undo after it closes. */
  session?: EditSession;
}

/** This window, not the underwater fix over it, which looks the same (.ed-view.uw-view). */
const MINE = ".ed-view:not(.uw-view)";

/** The tools the tool bar under the photos opens the editor at. */
export type EditTool = "red_eye" | "straighten";

export function EditView({ ids, startId, tool, onClose, onUnderwater, session }: Props) {
  const { notify } = useNotices();
  const [index, setIndex] = useState(Math.max(0, ids.indexOf(startId)));
  const photoId = ids[index] ?? startId;
  const [list, putList] = useState<EditList | null>(null);
  const setList = useCallback(
    (l: EditList | null) => {
      if (l) session?.note(l.photo_id, l.undo_steps);
      putList(l);
    },
    [session],
  );
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Partial<Record<EditKind, Record<string, unknown>>>>({});
  const [look, setLook] = useState<Look>("edited");
  const [crop, setCrop] = useState<Crop | null>(null);
  const [redEyeClicks, setRedEyeClicks] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [size, setSize] = useState({ w: 4, h: 3 });
  const [zoom, setZoom] = useState(1);
  const [title, setTitle] = useState<string | null>(null);
  const [suggested, setSuggested] = useState<Suggested | null>(null);
  /** Crop for me waiting for the engine (about half a second): what it is looking for, in plain words. */
  const [asking, setAsking] = useState<string | null>(null);
  const [handStraightened, setHandStraightened] = useState(false);
  /** The crop box's handle chosen last (grabbed or focused): the arrow keys move it. */
  const [handle, setHandle] = useState<Handle | QuadHandle | null>(null);
  /** The loupe while a corner or side is dragged: the point (fractions of the picture), the frame's size and the stage point, in pixels. */
  const [loupe, setLoupe] = useState<{ x: number; y: number; fw: number; fh: number; sx: number; sy: number; sw: number; sh: number } | null>(null);
  /** Once a handle is grabbed, the picture is also drawn at full size for the loupe (one ask per crop picture). */
  const [sharp, setSharp] = useState(false);
  /** Space held down: dragging moves a zoomed photo, even over the crop box. */
  const [spaceHeld, setSpaceHeld] = useState(false);
  /** "Zoom in first": a move asked for at Fit, said on the picture for a moment. */
  const [panHint, setPanHint] = useState(false);
  const hintTimer = useRef<number | undefined>(undefined);
  const hintAtFit = () => {
    setPanHint(true);
    window.clearTimeout(hintTimer.current);
    hintTimer.current = window.setTimeout(() => setPanHint(false), 2500);
  };
  useEffect(() => () => window.clearTimeout(hintTimer.current), []);
  const askSeq = useRef(0);
  const changed = useRef(session?.changed ?? new Set<number>());
  const frame = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const straightenBox = useRef<HTMLDivElement>(null);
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
  }, [photoId, setList]);

  useEffect(() => {
    setList(null);
    setDraft({});
    setCrop(null);
    setSuggested(null);
    setAsking(null);
    setHandStraightened(false);
    askSeq.current++;
    setRedEyeClicks(false);
    setZoom(1);
    void load();
  }, [load, setList]);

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
  // Edited or not: the engine's list of changes and turns as soon as it is loaded (it is answered
  // after every change, Undo, Redo and Back to the original), else the photo's own is_edited (CC-040).
  const hasChanges = list ? list.edits.length > 0 || list.quarter_turns !== 0 : !!summary?.is_edited;

  // The crop tool shows the photo with every change that comes before its crop: the turn (drawn
  // upright by the engine), the straighten, Quick Fix and the colours. A print found is drawn
  // straightened by its own angle (its box is on that picture). A print squared by a perspective crop
  // (CC-049) has its corners on the photo upright with no straighten, and is saved so; it is still shown
  // on the photo as straightened, its corners moved onto that picture (seenAngle). Only a photo already
  // squared, whose straighten comes after its perspective crop, shows its corners on the photo unstraightened.
  const shownSuggestion = crop && suggested ? (suggested.list[suggested.at] ?? null) : null;
  const quad = crop?.corners?.length === 4 ? crop.corners : null;
  const squaring = !!quad;
  const tryAngle = squaring ? null : (shownSuggestion?.angle ?? null);
  const seenAngle = squaring && !find("crop")?.params.corners ? Number((draft.straighten ?? find("straighten")?.params ?? {}).angle ?? 0) : 0;
  const shownList = useMemo(
    () => (list ? proposed(edits, tryAngle === null ? draft : { ...draft, straighten: { angle: tryAngle } }, crop ? (squaring && !seenAngle ? ["crop", "straighten"] : ["crop"]) : []) : null),
    [list, edits, draft, crop, tryAngle, squaring, seenAngle],
  );
  // A slider moving: the engine is asked once it rests; the picture on screen shows the move meanwhile.
  // The quarter turns are not in the list, so they name the picture too (a turn must draw it again).
  const moving = Object.values(draft).some(Boolean);
  const drawAt = { revision: list?.quarter_turns ?? 0, size: stageSize(room) };
  const edited = usePreview(look === "original" ? null : photoId, shownList, { ...drawAt, delay: moving ? REST_MS : 0 });
  const original = usePreview(look === "edited" ? null : photoId, list ? [] : null, drawAt);
  // the loupe's sharp picture: the crop tool's own picture at the largest size the engine draws a preview
  // ("screen"; preview_edit refuses "full"), asked for once a handle is grabbed
  const full = usePreview(sharp && crop && look !== "original" ? photoId : null, sharp && crop ? shownList : null, { revision: drawAt.revision, size: "screen" });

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
    [photoId, load, notify, setList],
  );

  /** Save one instruction's settings: add it, change it, or take it off when it is back at zero. */
  const straightenNote = useStraightenNote();
  const { firstTime: firstStraighten } = straightenNote;
  const save = useCallback(
    (kind: EditKind, params: Record<string, unknown>, label: string) => {
      const now = edits.find((e) => e.kind === kind);
      if (kind === "straighten" && !isNeutral(kind, params)) firstStraighten();
      // Nothing to save (Straighten for me finding the angle already saved, a slider let go where it
      // was): the setting leaves the moving ones altogether, so the picture is the saved one again.
      if ((now && JSON.stringify({ ...now.params, ...params }) === JSON.stringify(now.params)) || (!now && isNeutral(kind, params))) {
        setDraft(({ [kind]: _left, ...rest }) => rest);
        return;
      }
      if (now && isNeutral(kind, params)) void change(label, () => call("edits/remove_edit", { photo_id: photoId, edit_id: now.edit_id }));
      else if (now) void change(label, () => call("edits/update_edit", { photo_id: photoId, edit_id: now.edit_id, params }));
      else void change(label, () => call("edits/add_edit", { photo_ids: [photoId], edit: { kind, params } }));
    },
    [edits, change, photoId, firstStraighten],
  );

  const amount = (kind: EditKind): number => Number((draft[kind] ?? find(kind)?.params ?? {}).amount ?? 0);
  const angle = Number((draft.straighten ?? find("straighten")?.params ?? {}).angle ?? 0);
  // Straightening by hand a photo cropped to another shape than its own: the corners crop is offered live.
  const savedCrop = find("crop");
  const savedShape = savedCrop && RATIO_OF[savedCrop.params.shape as Shape]
    ? { shape: savedCrop.params.shape as Shape, orientation: (savedCrop.params.orientation === "tall" ? "tall" : "wide") as Crop["orientation"] }
    : null;
  const cornersOffer = useCornersOffer(photoId, angle, savedShape, handStraightened && !crop && summary?.media_kind !== "video");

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

  /** Take off these instructions one by one (one Undo step each); answers the list as it then is. */
  const removeAll = async (ids: number[]): Promise<EditList | null> => {
    let out: EditList | null = null;
    for (const edit_id of ids) out = await call("edits/remove_edit", { photo_id: photoId, edit_id });
    return out;
  };
  // Quick Fix is on a photo once: pressed again it changes nothing, and Quick Fixes stacked by an
  // earlier build (each one drawn again on the last) become one.
  const quickFix = () => {
    if (!guard()) return;
    const on = edits.filter((e) => e.kind === "quick_fix");
    if (!on.length) return void change("Quick Fix", () => call("edits/add_edit", { photo_ids: [photoId], edit: { kind: "quick_fix", params: {} } }));
    if (on.length === 1) return notify("Quick Fix is already on this photo. Its × under What you changed takes it off.", "info");
    void change("Quick Fix", () => removeAll(on.slice(1).map((e) => e.edit_id))).then(() =>
      notify(`Quick Fix was on this photo ${on.length} times; it is on once now. Undo brings the others back.`, "done"),
    );
  };
  // Auto Enhance is on a photo once too (the engine adds it again to no photo that has it)
  const autoEnhance = () => {
    if (!guard()) return;
    if (find("auto_enhance")) return notify("Auto Enhance is already on this photo. Its × under What you changed takes it off.", "info");
    void change("Auto Enhance", () => call("edits/add_edit", { photo_ids: [photoId], edit: { kind: "auto_enhance", params: {} } }));
  };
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
      if (Number(find("straighten")?.params.angle) === a.angle) {
        notify(`This photo is already straightened by ${signed(a.angle, "°")}.`, "done");
        return;
      }
      save("straighten", { angle: a.angle }, "Straighten for me");
    } catch (e) {
      setBusy(null);
      notify(`Straighten for me: ${editWords(e)}`, "error");
    }
  };
  /** Ask the engine for suggested crops; an older answer is thrown away once a newer ask is made. */
  const askCrops = async (params: { shape?: Shape; orientation?: Crop["orientation"] }, words: string): Promise<{ suggestions: CropSuggestion[]; notes: string[] } | null> => {
    const mine = ++askSeq.current;
    setAsking(words);
    try {
      const out = await call("edits/find_crop_suggestions", { photo_id: photoId, ...params });
      return mine === askSeq.current ? out : null;
    } catch (e) {
      if (mine !== askSeq.current) return null;
      if (e instanceof ApiCallError && e.code === "INVALID_INPUT") notify(`Crop for me cannot work on this photo: ${editWords(e)}`, "info");
      else notify(`Crop for me: ${editWords(e)}`, "error");
      return null;
    } finally {
      if (mine === askSeq.current) setAsking(null);
    }
  };
  const showSuggestions = (list: CropSuggestion[], notes: string[]) => {
    setRedEyeClicks(false);
    setSuggested({ list, notes, at: 0, moved: false });
    setCrop({ ...FULL, ...(list[0].crop as Partial<Crop>) });
  };
  const cropForMe = async () => {
    if (!guard()) return;
    const out = await askCrops({}, "Looking for the print…");
    if (!out) return;
    const list = ranked(out.suggestions);
    if (!list.length) {
      // nothing found: the crop tool stays open on the whole photo, to crop by hand
      setRedEyeClicks(false);
      setSuggested({ list: [], notes: out.notes, at: 0, moved: false, nothing: true });
      setCrop(FULL);
      return;
    }
    showSuggestions(list, out.notes);
  };
  const pickSuggestion = (step: number) => {
    if (!suggested || !crop) return;
    const n = suggested.list.length;
    if (n < 2) {
      notify(n ? "This is the only suggestion for this photo." : "There is no suggestion in this shape. Pick another shape, or drag the box.", "info");
      return;
    }
    const at = (suggested.at + step + n) % n;
    setSuggested({ ...suggested, at, moved: false });
    setCrop({ ...FULL, ...(suggested.list[at].crop as Partial<Crop>) });
  };
  /** A shape chosen in the crop tool: the box takes that shape; with Crop for me, the engine is asked again in that shape. */
  const chooseShape = async (shape: Shape, orientation: Crop["orientation"]) => {
    if (!crop) return;
    const { corners: _squared, ...box } = crop; // a shape chosen: a straight box again, not the print's corners
    const fitted = fitShape({ ...box, shape, orientation }, size);
    setCrop(fitted);
    if (!suggested) return;
    setSuggested({ list: [], notes: [], at: 0, moved: false });
    const out = await askCrops({ shape, orientation }, "Looking for a crop in that shape…");
    if (!out) return;
    const list = inShape(out.suggestions, shape, orientation, size.w / size.h);
    const words = SHAPES.find((s) => s.shape === shape)!.label;
    const none = `Nothing to suggest in the ${words} shape; the box is the largest one in the middle.`;
    setSuggested({ list, notes: [...out.notes, ...(list.length ? [] : [none])], at: 0, moved: false });
    if (list.length) setCrop({ ...FULL, ...(list[0].crop as Partial<Crop>) });
  };
  const showCornersOffer = () => {
    if (!cornersOffer || !guard()) return;
    showSuggestions([cornersOffer.suggestion], []);
  };
  const cancelCrop = () => {
    setHandle(null);
    setLoupe(null);
    setSharp(false);
    askSeq.current++;
    setAsking(null);
    setCrop(null);
    setSuggested(null);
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

  // Opened from the tool bar's Red-eye or Straighten: that tool is chosen, once, as soon as the photo's changes
  // are read (Red-eye works as its button here does; Straighten waits on its slider).
  const startTool = useRef(tool);
  useEffect(() => {
    if (!list || !startTool.current) return;
    const t = startTool.current;
    startTool.current = undefined;
    if (t === "red_eye") void redEye();
    else {
      const slider = straightenBox.current?.querySelector<HTMLInputElement>('input[type="range"]');
      straightenBox.current?.scrollIntoView?.({ block: "center" });
      slider?.focus();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list]);

  const startCrop = () => {
    if (!guard()) return;
    const now = find("crop");
    setRedEyeClicks(false);
    cancelCrop();
    setCrop(now ? ({ ...FULL, ...now.params } as Crop) : FULL);
  };
  /** Crop (Enter): save the box shown, after the straighten (the angle that squares a print found first);
   * or the print's corners as a perspective crop, which squares it (CC-049). */
  const useCrop = () => {
    if (!crop) return;
    if (quad) {
      const now = find("crop");
      const params = { shape: "free", orientation: crop.orientation, corners: quad.map(([x, y]) => [round(x), round(y)]) };
      const label = suggested ? "Crop for me" : "Crop";
      cancelCrop();
      if (now && JSON.stringify(now.params.corners) === JSON.stringify(params.corners) && !find("straighten")) return;
      setHandStraightened(false);
      void change(label, () => saveSquared(photoId, params));
      return;
    }
    const { shape, orientation, left, top, right, bottom } = crop;
    const full = left <= 0.0001 && top <= 0.0001 && right >= 0.9999 && bottom >= 0.9999;
    const now = find("crop");
    const st = find("straighten");
    const label = suggested ? "Crop for me" : "Crop";
    const turnTo = tryAngle;
    cancelCrop();
    if (full && turnTo === null && !now) {
      notify("The crop takes in the whole photo, so nothing was cropped. Drag the corners in first.", "info");
      return;
    }
    const params = full ? null : { shape, orientation, left: round(left), top: round(top), right: round(right), bottom: round(bottom) };
    const unchanged =
      turnTo === null && now && params && JSON.stringify({ ...now.params, ...params }) === JSON.stringify(now.params) && (!st || now.position > st.position);
    if (unchanged) return;
    setHandStraightened(false);
    void change(label, () => saveCropAfterStraighten(photoId, params, turnTo));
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
      // The editor's own Undo (and Ctrl+Z here) brings the changes back, so this is not on the app's undo history.
      notify("Back to the original. Undo (Ctrl+Z) brings your changes back.", "done"),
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
  const close = () => onClose([...changed.current], photoId);
  const toUnderwater = () => {
    if (isVideo) {
      notify("Videos cannot have the underwater fix.", "info");
      return;
    }
    onUnderwater(photoId);
  };

  /** An arrow key: the chosen handle moves by (dx, dy) screen pixels. */
  const nudge = (dx: number, dy: number) => {
    const r = frame.current?.getBoundingClientRect();
    if (!crop || !handle) return;
    const w = r?.width || 1000;
    const h = r?.height || 1000;
    if (suggested && !suggested.moved) setSuggested({ ...suggested, moved: true });
    if (isQuad(handle)) {
      if (quad) {
        const at = seenQuad![QUAD_HANDLES.indexOf(handle)];
        setCrop(squaredCrop(crop, dragSeen(quad, handle, { x: at.x + dx / w, y: at.y + dy / h })));
      }
      return;
    }
    setCrop(nudgeBox(crop, handle, dx / w, dy / h, fractionRatio(crop, size)));
  };

  // Keys: captured so Photo Review's own keys wait while the edit view is open.
  const onZoom = (dir: 1 | -1 | 0) => setZoom((z) => zoomStep(z, dir));
  const keys = useRef({ close, go, undo, redo, quickFix, turn, startCrop, useCrop, cancelCrop, cropForMe, pickSuggestion, suggested, straightenForMe, toUnderwater, crop, redEyeClicks, onZoom, asking, handle, nudge, zoom, hintAtFit });
  keys.current = { close, go, undo, redo, quickFix, turn, startCrop, useCrop, cancelCrop, cropForMe, pickSuggestion, suggested, straightenForMe, toUnderwater, crop, redEyeClicks, onZoom, asking, handle, nudge, zoom, hintAtFit };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (windowOver(MINE)) return; // the underwater fix or another window over it has the keys
      e.stopImmediatePropagation();
      const t = e.target as HTMLElement | null;
      // Space is "hold to move the photo" even from a slider or a tick box just used; only typing keeps it
      if (t && (e.key === " " ? typingIn(t) : t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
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
        if (k.crop || k.asking) k.cancelCrop();
        else if (k.redEyeClicks) setRedEyeClicks(false);
        else k.close();
      } else if (e.key === "Enter" && k.crop) k.useCrop();
      else if (e.key === " ") {
        // Space only ever means "hold to move the photo" here: never a focused button, never Photo Review's keys
        if (!e.repeat) {
          setSpaceHeld(true);
          if (k.crop && k.zoom <= 1) k.hintAtFit();
        }
      }
      else if (e.key.startsWith("Arrow") && k.crop && k.handle) {
        const step = e.shiftKey ? 10 : 1;
        k.nudge(e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0, e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0);
      } else if ((e.key === "ArrowUp" || e.key === "ArrowDown") && k.crop && k.suggested) k.pickSuggestion(e.key === "ArrowDown" ? 1 : -1);
      else if (e.key === "ArrowLeft") k.go(-1);
      else if (e.key === "ArrowRight") k.go(1);
      else if (key === "q") k.quickFix();
      else if (key === "r") k.turn(1);
      else if (key === "c" && e.shiftKey) void k.cropForMe();
      else if (key === "c") k.startCrop();
      else if (key === "s") void k.straightenForMe();
      else if (key === "u") k.toUnderwater();
      else handled = false;
      if (handled) e.preventDefault();
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.key !== " " || windowOver(MINE)) return;
      setSpaceHeld(false);
      const t = e.target as HTMLElement | null;
      if (t && typingIn(t)) return;
      // a focused button (or tick box) is pressed by Space's key-up: it must not be
      e.preventDefault();
      e.stopImmediatePropagation();
    };
    const onBlur = () => setSpaceHeld(false);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("keyup", onKeyUp, true);
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("keyup", onKeyUp, true);
      window.removeEventListener("blur", onBlur);
    };
  }, []);

  // --- crop corners -------------------------------------------------------------------------
  // A perspective crop's corners are kept on the photo upright (as saved); on screen they are on the
  // crop tool's picture, straightened by seenAngle. A corner dragged there is put back on the photo.
  const ratio = size.w / size.h;
  const seenQuad = quad ? outlineOnPicture(quad, seenAngle, ratio) : null;
  const dragSeen = (corners: number[][], h: QuadHandle, p: { x: number; y: number }) => {
    if (!seenAngle) return dragQuad(corners, h, p);
    const to = pictureToPhoto({ x: clamp(p.x), y: clamp(p.y) }, seenAngle, ratio);
    return dragQuad(corners, h, to);
  };
  const drag = useRef<{ handle: Handle | QuadHandle; start: Crop; x: number; y: number } | null>(null);
  const at = (e: { clientX: number; clientY: number }) => {
    const r = frame.current?.getBoundingClientRect();
    if (!r || !r.width || !r.height) return { x: 0, y: 0 };
    return { x: clamp((e.clientX - r.left) / r.width), y: clamp((e.clientY - r.top) / r.height) };
  };
  /** The loupe at this pointer: centred on it, kept whole in the stage, while a corner or side is dragged. */
  const showLoupe = (e: { clientX: number; clientY: number }, p: { x: number; y: number }) => {
    const f = frame.current?.getBoundingClientRect();
    const st = stage.current?.getBoundingClientRect();
    const top = st?.top ?? 0;
    // the part of the stage on screen (the window may cut it short)
    const sh = st ? Math.min(st.bottom, window.innerHeight || st.bottom) - top : room.h;
    const z = pageZoom();
    setLoupe({ x: p.x, y: p.y, fw: (f?.width || z) / z, fh: (f?.height || z) / z, sx: (e.clientX - (st?.left ?? 0)) / z, sy: (e.clientY - top) / z, sw: (st?.width || room.w * z) / z, sh: sh > 0 ? sh / z : room.h });
  };
  const onCropDown = (h: Handle | QuadHandle) => (e: ReactPointerEvent) => {
    if (!crop || spaceHeld || e.button !== 0) return; // Space held or the middle button: the drag moves the zoomed photo instead
    e.stopPropagation();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    const p = at(e);
    drag.current = { handle: h, start: crop, x: p.x, y: p.y };
    setHandle(h);
    if (h !== "move") {
      setSharp(true);
      showLoupe(e, p);
    }
  };
  const onCropMove = (e: ReactPointerEvent) => {
    const d = drag.current;
    if (!d || !crop) return;
    if (suggested && !suggested.moved) setSuggested({ ...suggested, moved: true });
    const p = at(e);
    if (isQuad(d.handle)) {
      // a corner of the print goes where the pointer is, on its own (CC-049)
      setCrop((c) => (c?.corners ? squaredCrop(c, dragSeen(c.corners, d.handle as QuadHandle, p)) : c));
    } else setCrop(dragBox(d.start, d.handle, { x: d.x, y: d.y }, p, fractionRatio(d.start, size)));
    if (d.handle !== "move") showLoupe(e, p);
  };
  const onCropUp = () => {
    drag.current = null;
    setLoupe(null);
  };
  const onPictureClick = (e: ReactMouseEvent) => {
    if (!redEyeClicks || crop || look !== "edited") return;
    const r = frame.current?.getBoundingClientRect();
    if (!r || !r.width) return;
    addEyes([{ x: round((e.clientX - r.left) / r.width), y: round((e.clientY - r.top) / r.height), radius: 0.02 }], "Red-eye");
  };

  // --- what is shown ------------------------------------------------------------------------
  // The print Crop for me found, drawn over the picture where the box is (fractions of the crop tool's picture).
  const outline = seenQuad
    ? seenQuad
    : shownSuggestion?.print_corners?.length === 4
      ? outlineOnPicture(shownSuggestion.print_corners, shownSuggestion.angle, size.w / size.h)
      : null;
  const outlineNotes = outline && suggested ? printNotes(suggested.notes) : [];
  // Crop for me found nothing: its notes, said plainly on the picture as well as in the panel.
  const nothingFound = suggested?.nothing && !asking ? `${suggested.notes.join(" ")} Drag the corners to crop by hand.` : null;
  const name = summary?.file_name ?? `photo ${photoId}`;
  const picture = (which: "edited" | "original") => {
    const st = which === "edited" ? edited : original;
    if (isVideo) return <div className="ed-message">Videos cannot be edited; only photos can.</div>;
    if (loadError) return <div className="ed-message error">This photo could not be opened: {loadError}</div>;
    if (st.error && !st.picture) return <div className="ed-message error">The picture could not be drawn: {st.error}</div>;
    if (!st.picture) return <div className="ed-message">Drawing the photo…</div>;
    const mine = which === "edited";
    const live = mine && (moving || tryAngle !== null) && shownList ? liveLook(st.picture.edits, shownList, size) : undefined;
    return (
      <FitPicture
        src={st.picture.url}
        alt={mine ? `${name}, edited` : `${name}, original`}
        zoom={zoom}
        label={look === "side" ? (mine ? "With changes" : "Original") : undefined}
        frameRef={mine ? frame : undefined}
        frameClass={`${redEyeClicks && mine ? "clicking" : ""}${spaceHeld ? " spacing" : ""}`}
        onClick={mine ? onPictureClick : undefined}
        onPointerMove={mine ? onCropMove : undefined}
        onPointerUp={mine ? onCropUp : undefined}
        onSize={mine ? setSize : undefined}
        pan={mine && redEyeClicks ? false : mine && crop ? (e) => !(e.target as Element).closest?.(".ed-crop") : true}
        grabbing={spaceHeld}
        onPanAtFit={hintAtFit}
        onZoom={mine ? onZoom : undefined}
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
        {mine && crop && quad && (
          <div className="ed-crop ed-quad" aria-label="The print's corners">
            <svg className="ed-quad-shade" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <path fillRule="evenodd" d={`M0,0H100V100H0Z M${seenQuad!.map(({ x, y }) => `${x * 100},${y * 100}`).join(" L")}Z`} />
            </svg>
            {QUAD_HANDLES.map((h, i) => (
              <span
                key={h}
                className={`ed-quad-corner${handle === h ? " chosen" : ""}`}
                style={{ left: `${clamp(seenQuad![i].x) * 100}%`, top: `${clamp(seenQuad![i].y) * 100}%` }}
                role="button"
                tabIndex={0}
                aria-label={`${QUAD_WORDS[h]}: drag it, or use the arrow keys`}
                onFocus={() => setHandle(h)}
                onPointerDown={onCropDown(h)}
              />
            ))}
          </div>
        )}
        {mine && crop && !quad && (
          <div
            className="ed-crop"
            style={{ left: `${crop.left * 100}%`, top: `${crop.top * 100}%`, width: `${(crop.right - crop.left) * 100}%`, height: `${(crop.bottom - crop.top) * 100}%` }}
            onPointerDown={onCropDown("move")}
          >
            <span className="ed-third v1" />
            <span className="ed-third v2" />
            <span className="ed-third h1" />
            <span className="ed-third h2" />
            {[...SIDES, ...CORNERS].map((h) => (
              <span
                key={h}
                className={`${CORNERS.includes(h) ? "ed-corner" : "ed-side"} ${h}${handle === h ? " chosen" : ""}`}
                role="button"
                tabIndex={0}
                aria-label={`${HANDLE_WORDS[h]}: drag it, or use the arrow keys`}
                onFocus={() => setHandle(h)}
                onPointerDown={onCropDown(h)}
              />
            ))}
          </div>
        )}
        {mine && crop && outline && (
          <>
            <svg className="ed-outline" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="The print found" role="img">
              <polygon className="halo" points={outline.map((p) => `${p.x * 100},${p.y * 100}`).join(" ")} />
              <polygon className="line" points={outline.map((p) => `${p.x * 100},${p.y * 100}`).join(" ")} />
            </svg>
            {!quad &&
              outline.map((p, i) => (
                <span key={i} className="ed-outline-dot" style={{ left: `${p.x * 100}%`, top: `${p.y * 100}%` }} aria-hidden="true" />
              ))}
            {outlineNotes.length > 0 && (
              <span className="ed-outline-note" style={outlineNoteAt(outline)}>
                {outlineNotes.join(" ")}
              </span>
            )}
          </>
        )}
        {mine && crop && nothingFound && (
          <span className="ed-found-none" role="status">
            {nothingFound}
          </span>
        )}
        {mine && asking && (
          <span className="ed-looking" role="status">
            <LoaderCircle size={16} aria-hidden="true" className="ed-spin" /> {asking}
          </span>
        )}
        {look !== "edited" && list && !hasChanges && (!mine || look === "original") && <span className="ed-same">This photo has no changes</span>}
        {mine && panHint && zoom <= 1 && (
          <span className="ed-pan-hint" role="status">
            Zoom in first (Ctrl+scroll) to move around
          </span>
        )}
        {st.drawing && <span className="ed-drawing">Drawing…</span>}
        {st.error && st.picture && <span className="ed-drawing error">{st.error}</span>}
      </FitPicture>
    );
  };

  // Quick Fixes stacked by an earlier build show as one line that says how many; its × takes them all off.
  const quickFixes = edits.filter((e) => e.kind === "quick_fix");
  const changes: ChangeLine[] = [
    ...edits
      .filter((e) => e.kind !== "quick_fix" || e === quickFixes[0])
      .map((e) => {
        const w = changeWords(e);
        const ids = e.kind === "quick_fix" ? quickFixes.map((q) => q.edit_id) : [e.edit_id];
        const detail = ids.length > 1 ? `${w.detail}, applied ${ids.length} times` : w.detail;
        return { key: `e${e.edit_id}`, ...w, detail, remove: () => guard() && void change(`Remove ${w.label}`, () => removeAll(ids)) };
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
        {(list || summary) && (
          <span className={`ed-state${hasChanges ? " on" : ""}`} role="status" title={hasChanges ? "This photo has changes; the original file is kept as it was" : "This photo has no changes"}>
            {hasChanges ? "Edited" : "Not edited"}
          </span>
        )}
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
        <span className="ed-show-label" id="ed-show-label">
          Show:
        </span>
        <div className="seg" role="group" aria-label="Show" aria-describedby="ed-show-label">
          {(["edited", "original", "side"] as Look[]).map((l) => (
            <button
              key={l}
              className={look === l ? "on" : ""}
              aria-pressed={look === l}
              title={l === "edited" ? (hasChanges ? "The photo with your changes" : "This photo has no changes yet") : l === "original" ? "The photo as it was taken, without changes" : "The original and the photo with your changes, side by side"}
              onClick={() => setLook(l)}
            >
              {l === "edited" ? (hasChanges ? "With changes" : "No changes yet") : l === "original" ? "Original" : "Side by side"}
            </button>
          ))}
        </div>
        <CloseButton onClose={close} />
      </header>
      <div className="ed-main">
        <div className={`ed-stage${crop ? " cropping" : ""}`} ref={stage}>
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
          {loupe && crop && edited.picture && look !== "original" && (() => {
            const L = 180;
            const K = 3.5;
            const pos = loupePlace({ x: loupe.sx, y: loupe.sy }, { w: loupe.sw, h: loupe.sh }, L);
            const ww = loupe.fw * K;
            const wh = loupe.fh * K;
            const pts = outline?.map((q) => `${q.x * 100},${q.y * 100}`).join(" ");
            return (
              <div className="ed-loupe" data-place={pos.place} style={{ left: pos.left, top: pos.top, width: L, height: L, pointerEvents: "none" }} aria-hidden="true">
                <div className="ed-loupe-world" style={{ width: ww, height: wh, left: L / 2 - loupe.x * ww, top: L / 2 - loupe.y * wh }}>
                  <img src={full.picture?.url ?? edited.picture.url} alt="" draggable={false} />
                  {!quad && (
                    <span
                      className="ed-loupe-crop"
                      style={{ left: `${crop.left * 100}%`, top: `${crop.top * 100}%`, width: `${(crop.right - crop.left) * 100}%`, height: `${(crop.bottom - crop.top) * 100}%` }}
                    />
                  )}
                  {pts && (
                    <svg className="ed-outline" viewBox="0 0 100 100" preserveAspectRatio="none">
                      <polygon className="halo" points={pts} />
                      <polygon className="line" points={pts} />
                    </svg>
                  )}
                </div>
                <span className="ed-loupe-cross h" />
                <span className="ed-loupe-cross v" />
              </div>
            );
          })()}
          <button className="ed-arrow right" aria-label="Next photo" onClick={() => go(1)}>
            <ChevronRight size={20} aria-hidden="true" />
          </button>
        </div>
        <aside className="ed-panel">
          {crop ? (
            <div className="box">
              <div className="box-head">
                <span className="box-title ed-box-title">{suggested ? "Crop for me" : "Crop"}</span>
              </div>
              <div className="box-body ed-col">
                {suggested && (
                  <div className="ed-sugg" aria-label="Suggested crops">
                    {suggested.list.length > 1 && (
                      <div className="ed-sugg-step">
                        <button className="btn" aria-label="Previous suggestion" title="Previous suggestion (Up arrow)" onClick={() => pickSuggestion(-1)}>
                          <ChevronLeft size={14} aria-hidden="true" />
                        </button>
                        <span className="ed-grow">
                          Suggestion {suggested.at + 1} of {suggested.list.length}
                        </span>
                        <button className="btn" aria-label="Next suggestion" title="Next suggestion (Down arrow)" onClick={() => pickSuggestion(1)}>
                          <ChevronRight size={14} aria-hidden="true" />
                        </button>
                      </div>
                    )}
                    {suggested.list.map((s, i) => {
                      const Icon = KIND_ICON[s.kind];
                      return (
                        <button
                          key={i}
                          className={`ed-sugg-item${i === suggested.at ? " on" : ""}`}
                          aria-pressed={i === suggested.at}
                          onClick={() => {
                            setSuggested({ ...suggested, at: i, moved: false });
                            setCrop({ ...FULL, ...(s.crop as Partial<Crop>) });
                          }}
                        >
                          <Icon size={14} aria-hidden="true" /> <span>{suggestionWords(s)}</span>
                        </button>
                      );
                    })}
                    {asking && (
                      <p className="ed-hint ed-asking" role="status">
                        <LoaderCircle size={14} aria-hidden="true" className="ed-spin" /> {asking}
                      </p>
                    )}
                    {!asking && suggested.nothing && (
                      <p className="ed-warn ed-none">Crop for me found nothing to suggest. The box takes in the whole photo: drag its corners to crop by hand.</p>
                    )}
                    {suggested.moved && <p className="ed-hint">{quad ? "You moved a corner: Crop squares the print as it is now." : "You moved the box: Crop saves it as it is now."}</p>}
                    {suggested.notes.map((n) => (
                      <p key={n} className="ed-hint ed-note">
                        {n}
                      </p>
                    ))}
                  </div>
                )}
                <p className="ed-hint">
                  {quad
                    ? "Drag any corner of the print on its own to where the print's corner is; Crop makes the print flat and square. Zoom in for fine work."
                    : "Drag a corner or a side, or drag inside the box to move it. Zoom in for fine work."}
                </p>
                <div className="ed-shapes">
                  {SHAPES.map((s) => (
                    <button key={s.shape} className={`btn${crop.shape === s.shape ? " on" : ""}`} aria-pressed={crop.shape === s.shape} onClick={() => void chooseShape(s.shape, crop.orientation)}>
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
                    void chooseShape(crop.shape, crop.orientation === "wide" ? "tall" : "wide");
                  }}
                >
                  {crop.orientation === "wide" ? "Make it tall" : "Make it wide"}
                </button>
                <div className="ed-pair">
                  <button className="btn primary" onClick={useCrop}>
                    Crop <span className="kbd">Enter</span>
                  </button>
                  <button className="btn" onClick={cancelCrop}>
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
              <div className="box" ref={straightenBox}>
                <div className="box-head">
                  <span className="box-title ed-box-title">Straighten</span>
                  <StraightenHelpButton onClick={straightenNote.ask} />
                </div>
                <div className="box-body ed-col">
                  {straightenNote.open && <StraightenNote onClose={straightenNote.close} />}
                  <Slider
                    label="Angle"
                    value={angle}
                    min={-45}
                    max={45}
                    step={0.5}
                    standard={0}
                    words={(v) => signed(v, "°")}
                    onMove={(v) => {
                      if (!guard()) return;
                      setHandStraightened(true);
                      setDraft((d) => ({ ...d, straighten: { angle: v } }));
                    }}
                    onSave={(v) => list && save("straighten", { angle: v }, "Straighten")}
                  />
                  <button className="btn wide ed-left" onClick={() => void straightenForMe()}>
                    <Ruler size={14} aria-hidden="true" /> <span className="ed-grow">Straighten for me</span> <span className="kbd">S</span>
                  </button>
                  <button
                    className={`btn wide ed-left${asking ? " ed-busy" : ""}`}
                    aria-busy={asking ? true : undefined}
                    title="Finds a print lying on a desk, a table, carpet or a scanner, or frames the subject (Shift+C)"
                    onClick={() => void cropForMe()}
                  >
                    {asking ? <LoaderCircle size={14} aria-hidden="true" className="ed-spin" /> : <CropIcon size={14} aria-hidden="true" />}{" "}
                    <span className="ed-grow">{asking ? `Crop for me: ${asking[0].toLowerCase()}${asking.slice(1)}` : "Crop for me"}</span> <span className="kbd">Shift+C</span>
                  </button>
                  {cornersOffer && (
                    <p className="ed-hint ed-offer">
                      <Frame size={14} aria-hidden="true" />
                      <span className="ed-grow">
                        Crop for me: {cornersOffer.suggestion.reason.toLowerCase()}, keeping the {SHAPES.find((s) => s.shape === cornersOffer.suggestion.crop.shape)?.label ?? "crop's"} shape.
                      </span>
                      <button className="link" onClick={showCornersOffer}>
                        Show it
                      </button>
                    </p>
                  )}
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

/** A field that takes typed text, where Space is a space (not a slider, tick box or radio button). */
function typingIn(t: HTMLElement): boolean {
  if (t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable) return true;
  return t.tagName === "INPUT" && !["range", "checkbox", "radio", "button", "submit"].includes((t as HTMLInputElement).type);
}
