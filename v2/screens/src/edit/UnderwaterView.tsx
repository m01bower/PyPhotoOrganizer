/**
 * The Underwater fix (Spec 7, Underwater fix; key U, Actions › Underwater fix).
 * - The first time, the depth model is downloaded with a progress bar.
 * - Opening it turns the fix on for the photos (each one measured on its own; one Undo step);
 *   the distance maps not yet made are worked out by a job, with a progress bar.
 * - Whole dive shows every photo of the dive; its sliders change all of them except the ones
 *   touched up by hand. This photo gives every slider for one photo, with a live picture.
 * Every change goes through core.underwater; Undo goes through the edits contract.
 */
import type { EditSession } from "./editUndo";
import { ChevronLeft, ChevronRight, Layers, TriangleAlert, Undo2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiCallError, call, photoImage } from "../api/client";
import type { BatchResult, EditList, JobStatus, Touchups, TouchupsChange, UnderwaterFix, UnderwaterModel, WaterType } from "../api/types";
import { jobFailures, usePhotoSummaries, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { plainDate } from "../api/filters";
import { ChangesBox, type ChangeLine } from "./ChangesBox";
import { STANDARD_TOUCHUPS, changeWords, dropPicture, editWords, fetchPicture, proposed, signed, type Picture } from "./engine";
import { DEPTH_LEGEND, FitPicture, ZoomButtons, useColouredDepth, zoomStep } from "./Stage";
import { Slider } from "./Slider";
import { REST_MS, usePreview } from "./usePreview";
import { BackToPhotos } from "../components/BackToPhotos";
import { reasonsWords } from "../state/failureWords";
import { windowOver } from "../state/keyScope";
import { CloseButton } from "../components/CloseButton";

type Phase =
  | { kind: "checking" }
  | { kind: "model"; model: UnderwaterModel }
  | { kind: "progress"; words: string; done: number; total: number | null }
  | { kind: "ready" }
  | { kind: "error"; words: string };

type SliderKey = Exclude<keyof Touchups, "water_type">;
const FIX_SLIDERS: { key: SliderKey; label: string; hint?: string; min: number; words: (v: number) => string }[] = [
  { key: "depth", label: "Depth", hint: "Extra colour for things farther away", min: 0, words: (v) => String(v) },
  { key: "strength", label: "Strength", min: 0, words: (v) => `${v}%` },
  { key: "warmth", label: "Warmth", min: -100, words: (v) => (v === 0 ? "0" : `${Math.abs(v)} ${v > 0 ? "warmer" : "cooler"}`) },
  { key: "tint", label: "Tint", min: -100, words: (v) => (v === 0 ? "0" : `${Math.abs(v)} ${v > 0 ? "more magenta" : "greener"}`) },
];
const LIGHT_SLIDERS: { key: SliderKey; label: string }[] = [
  { key: "brightness", label: "Brightness" },
  { key: "contrast", label: "Contrast" },
  { key: "saturation", label: "Saturation" },
];
const WATER: { type: WaterType; label: string }[] = [
  { type: "blue_ocean", label: "Blue ocean" },
  { type: "green_lake", label: "Green lake" },
];
const POLL_MS = 700;

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function failedWords(r: BatchResult): string | null {
  if (!r.failed.length) return null;
  const why = reasonsWords(r.failed);
  return r.failed.length === 1 ? why : `${r.failed.length} photos could not be changed: ${why}`;
}

interface Props {
  ids: number[];
  startId: number;
  /** The photos changed, and the photo last shown (the grid goes back to it). */
  onClose: (changed: number[], last: number) => void;
  onEditTools: (photoId: number, changed: number[]) => void;
  /** What this visit changes, for its one step in the app's Undo after it closes. */
  session?: EditSession;
}

export function UnderwaterView({ ids, startId, onClose, onEditTools, session }: Props) {
  const { notify } = useNotices();
  const [phase, setPhase] = useState<Phase>({ kind: "checking" });
  const [dive, setDive] = useState<number[]>(ids.length > 1 ? ids : [startId]);
  const [byHand, setByHand] = useState(ids.length > 1);
  const [mode, setMode] = useState<"photo" | "dive">(ids.length > 1 ? "dive" : "photo");
  const [photoId, setPhotoId] = useState(startId);
  const [fixes, setFixes] = useState<Record<number, UnderwaterFix>>({});
  const [list, setList] = useState<EditList | null>(null);
  const [draft, setDraft] = useState<TouchupsChange>({});
  const [diveValues, setDiveValues] = useState<Touchups>(STANDARD_TOUCHUPS);
  const [look, setLook] = useState<"edited" | "original" | "side">("edited");
  const [zoom, setZoom] = useState(1);
  const [where, setWhere] = useState<string | null>(null);
  const [depthMap, setDepthMap] = useState<Picture | { error: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [gap, setGap] = useState<number | null>(null);
  const [gapText, setGapText] = useState<string | null>(null);
  const changed = useRef(session?.changed ?? new Set<number>());
  const lastChanged = useRef<number | null>(null);
  const alive = useRef(true);
  usePhotoSummaries(dive);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  /** The photos' new thumbnails: fetch their summaries again (the thumbnail version went up). */
  const refreshSummaries = useCallback(async (which: number[]) => {
    for (let i = 0; i < which.length; i += 20) {
      const found = await Promise.all(which.slice(i, i + 20).map((id) => call("filters/get_photo", { photo_id: id }).then((d) => d.summary).catch(() => null)));
      photoStore.put(found.filter((p): p is NonNullable<typeof p> => p !== null));
    }
  }, []);

  const loadFixes = useCallback(async (which: number[]) => {
    const got: Record<number, UnderwaterFix> = {};
    for (let i = 0; i < which.length; i += 20) {
      const part = await Promise.all(which.slice(i, i + 20).map((id) => call("underwater/get_underwater_fix", { photo_id: id }).catch(() => null)));
      part.forEach((f) => f && (got[f.photo_id] = f));
    }
    if (alive.current) setFixes((old) => ({ ...old, ...got }));
    return got;
  }, []);

  const followJob = useCallback(async (jobId: number, words: string): Promise<JobStatus> => {
    setPhase({ kind: "progress", words, done: 0, total: null });
    const end = await waitForJob(jobId, POLL_MS, (s) => {
      if (alive.current) setPhase({ kind: "progress", words, done: s.progress_done, total: s.progress_total });
    });
    return end;
  }, []);

  /** Turn the fix on for these photos, then work out the distance maps they still need. */
  const addFix = useCallback(
    async (which: number[]) => {
      setPhase({ kind: "progress", words: `Measuring ${plural(which.length, "photo")}…`, done: 0, total: null });
      await session?.remember(which); // how they were before
      const r = await call("underwater/add_underwater_fix", { photo_ids: which });
      const bad = failedWords(r);
      if (bad) notify(bad, "warn");
      if (r.changed) {
        which.forEach((id) => changed.current.add(id));
        lastChanged.current = which.find((id) => !r.failed.some((f) => f.id === id)) ?? lastChanged.current;
      }
      if (r.job_id !== null) {
        const end = await followJob(r.job_id, "Working out how far away things are in each photo");
        if (end.state !== "succeeded") {
          const why = jobFailures(end)[0];
          notify(`The distances could not all be worked out${why ? `: ${why}` : ""}. The fix still works, a little less well on far things.`, "warn");
        }
      }
      await Promise.all([loadFixes(which), refreshSummaries(which)]);
      if (alive.current) setPhase({ kind: "ready" });
    },
    [notify, followJob, loadFixes, refreshSummaries, session],
  );

  const start = useCallback(async () => {
    setPhase({ kind: "checking" });
    try {
      let model = await call("underwater/get_underwater_model", {});
      if (!model.downloaded && model.download_job_id !== null) {
        const end = await followJob(model.download_job_id, `Downloading ${model.name}`);
        if (end.state !== "succeeded") throw new Error(`The download did not finish${jobFailures(end)[0] ? `: ${jobFailures(end)[0]}` : "."}`);
        model = await call("underwater/get_underwater_model", {});
      }
      if (!model.downloaded) {
        setPhase({ kind: "model", model });
        return;
      }
      let photos = ids;
      if (ids.length <= 1) {
        const d = await call("underwater/get_dive", { photo_id: startId });
        photos = d.photo_ids.length ? d.photo_ids : [startId];
        setGap(d.gap_minutes);
      }
      if (!alive.current) return;
      setDive(photos);
      await addFix(ids.length > 1 ? ids : [startId]);
      if (ids.length <= 1) await loadFixes(photos);
    } catch (e) {
      if (alive.current) setPhase({ kind: "error", words: editWords(e) });
    }
  }, [ids, startId, followJob, addFix, loadFixes]);

  useEffect(() => {
    void start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const download = async () => {
    try {
      const job = await call("underwater/start_underwater_model_download", {});
      const end = await followJob(job, "Downloading the helper file for the underwater fix");
      if (end.state !== "succeeded") {
        const why = jobFailures(end)[0];
        setPhase({ kind: "error", words: `The download did not finish${why ? `: ${why}` : "."} Check the internet connection and try again.` });
        return;
      }
      await start();
    } catch (e) {
      if (e instanceof ApiCallError && e.code === "CONFLICT") await start();
      else setPhase({ kind: "error", words: editWords(e) });
    }
  };

  // --- one photo ----------------------------------------------------------------------------
  const fix = fixes[photoId];
  const loadList = useCallback(async () => {
    try {
      setList(await call("edits/get_edits", { photo_id: photoId }));
    } catch {
      setList(null);
    }
  }, [photoId]);
  useEffect(() => {
    if (phase.kind !== "ready" || mode !== "photo") return;
    setDraft({});
    setDepthMap(null);
    void loadList();
  }, [phase.kind, mode, loadList]);

  const values: Touchups = { ...STANDARD_TOUCHUPS, ...(fix?.touchups ?? fix?.measured ?? {}), ...draft };
  const previewList = useMemo(() => {
    if (!list || mode !== "photo" || phase.kind !== "ready") return null;
    if (look === "original") return [];
    return proposed(list.edits, Object.keys(draft).length ? { underwater: draft as Record<string, unknown> } : {});
  }, [list, mode, phase.kind, look, draft]);
  // a touch-up slider moving: the engine draws it once the slider rests, keeping the picture on screen meanwhile
  const turns = list?.quarter_turns ?? 0;
  const preview = usePreview(mode === "photo" ? photoId : null, previewList, { revision: turns, delay: Object.keys(draft).length ? REST_MS : 0 });
  const original = usePreview(mode === "photo" && look === "side" ? photoId : null, list ? [] : null, { revision: turns });
  const depthUrl = useColouredDepth(depthMap && "url" in depthMap ? depthMap.url : null);
  useEffect(() => setZoom(1), [photoId, mode]);

  // The dive's place and day for the top bar ("8 photos, Flower Garden Banks, 13 August 2022").
  const firstId = dive[0];
  useEffect(() => {
    let live = true;
    setWhere(null);
    call("filters/get_photo", { photo_id: firstId })
      .then((d) => {
        const place = d.place?.city ?? d.place?.region ?? d.place?.country ?? null;
        const day = d.summary.taken && d.summary.taken.precision !== "year" && d.summary.taken.precision !== "month" ? plainDate(d.summary.taken.value.slice(0, 10)) : null;
        if (live) setWhere([place, day].filter(Boolean).join(", ") || null);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [firstId]);

  useEffect(() => () => {
    if (depthMap && "url" in depthMap) dropPicture(depthMap);
  }, [depthMap]);

  // --- changes ------------------------------------------------------------------------------
  const run = useCallback(
    async (doing: string, which: number[], fn: () => Promise<BatchResult & { kept_own?: number }>, done?: (r: BatchResult & { kept_own?: number }) => string | null) => {
      if (busy) {
        notify(`Still working: ${busy}. Try again in a moment.`, "info");
        return;
      }
      setBusy(doing);
      try {
        await session?.remember(which);
        const r = await fn();
        if (doing === "Undo") await session?.remember(which, true);
        const bad = failedWords(r);
        if (bad) notify(`${doing}: ${bad}`, "warn");
        if (r.changed) {
          which.forEach((id) => changed.current.add(id));
          lastChanged.current = which[0] ?? lastChanged.current;
        }
        const words = done?.(r);
        if (words) notify(words, "done");
        await Promise.all([loadFixes(which), refreshSummaries(which)]);
        if (mode === "photo") await loadList();
      } catch (e) {
        notify(`${doing}: ${editWords(e)}`, "error");
      } finally {
        if (alive.current) {
          setBusy(null);
          setDraft({});
        }
      }
    },
    [busy, notify, loadFixes, refreshSummaries, mode, loadList, session],
  );

  const fixedInDive = dive.filter((id) => fixes[id]?.on);
  const keptOwnWords = (r: { kept_own?: number }) =>
    r.kept_own ? `${plural(r.kept_own, "photo")} you touched up yourself ${r.kept_own === 1 ? "keeps its" : "keep their"} own settings.` : null;

  const needFixOn = (): boolean => {
    if (phase.kind === "model") {
      notify("Download the helper file first, with the button over the photo; it is needed once on this computer.", "info");
      return false;
    }
    if (phase.kind !== "ready") {
      notify("The fix is still starting. Try again in a moment.", "info");
      return false;
    }
    if (mode === "photo" && !fix?.on) {
      notify("The fix is off on this photo. Click Turn the fix on first.", "info");
      return false;
    }
    if (mode === "dive" && !fixedInDive.length) {
      notify("The fix is off on every photo of this dive. Click Fix the whole dive first.", "info");
      return false;
    }
    return true;
  };

  const saveTouchup = (change: TouchupsChange) => {
    if (!needFixOn()) return;
    if (mode === "photo") {
      const now = { ...STANDARD_TOUCHUPS, ...(fix?.touchups ?? {}) };
      if (Object.entries(change).every(([k, v]) => now[k as keyof Touchups] === v)) {
        setDraft({});
        return;
      }
      void run("Touch-up", [photoId], () => call("underwater/set_underwater_touchups", { photo_ids: [photoId], touchups: change }));
    } else {
      setDiveValues((v) => ({ ...v, ...change }));
      void run("Touch-up", fixedInDive, () => call("underwater/set_underwater_touchups", { photo_ids: fixedInDive, touchups: change }), keptOwnWords);
    }
  };

  const moveTouchup = (change: TouchupsChange) => {
    if (mode === "photo") {
      if (needFixOn()) setDraft((d) => ({ ...d, ...change }));
    } else setDiveValues((v) => ({ ...v, ...change }));
  };

  const undo = async () => {
    const target = lastChanged.current ?? (mode === "photo" ? photoId : fixedInDive[0]);
    if (target === undefined || target === null) {
      notify("Nothing to undo here yet.", "info");
      return;
    }
    await run("Undo", dive, async () => {
      try {
        return await call("edits/undo_edit", { photo_id: target });
      } catch (e) {
        if (e instanceof ApiCallError && e.code === "CONFLICT") {
          notify("Nothing to undo on these photos.", "info");
          return { changed: 0, failed: [] };
        }
        throw e;
      }
    });
  };

  const removeFix = () => {
    const which = mode === "photo" ? [photoId] : dive;
    if (!which.some((id) => fixes[id]?.on)) {
      notify(mode === "photo" ? "The fix is already off on this photo." : "The fix is already off on every photo of this dive.", "info");
      return;
    }
    void run(mode === "photo" ? "Remove the fix" : "Remove from all", which, () => call("underwater/remove_underwater_fix", { photo_ids: which }), (r) =>
      r.changed ? `The fix is off on ${plural(r.changed, "photo")}. Undo puts it back.` : null,
    );
  };

  const toDive = async () => {
    if (mode === "dive") return;
    setMode("dive");
    const off = dive.filter((id) => !fixes[id]?.on);
    if (off.length) {
      try {
        await addFix(off);
      } catch (e) {
        notify(`Fixing the whole dive: ${editWords(e)}`, "error");
        setPhase({ kind: "ready" });
      }
    }
  };
  // The whole dive's sliders start at the values of a photo nobody touched up by hand.
  const diveShown = useRef(false);
  useEffect(() => {
    if (diveShown.current || phase.kind !== "ready" || mode !== "dive") return;
    const f = dive.map((id) => fixes[id]).find((x) => x?.on && !x.touched_by_operator && x.touchups);
    if (!f?.touchups) return;
    diveShown.current = true;
    setDiveValues({ ...STANDARD_TOUCHUPS, ...f.touchups });
  }, [phase.kind, mode, dive, fixes]);
  const openPhoto = (id: number) => {
    setPhotoId(id);
    setMode("photo");
    setLook("edited");
  };

  const toggleDepthMap = async () => {
    if (mode !== "photo") {
      notify("The depth map is shown for one photo at a time. Click a photo first.", "info");
      return;
    }
    if (depthMap) {
      setDepthMap(null);
      return;
    }
    try {
      setDepthMap(await fetchPicture("underwater/get_depth_map", { photo_id: photoId, size: "screen" }));
    } catch (e) {
      const words =
        e instanceof ApiCallError && e.code === "PRECONDITION_FAILED"
          ? "This photo's depth map is not ready yet. It is worked out when the fix is turned on; wait for the progress bar to finish."
          : editWords(e);
      setDepthMap({ error: words });
    }
  };

  const changeGap = async () => {
    const minutes = Number(gapText);
    if (!Number.isInteger(minutes) || minutes < 5 || minutes > 720) {
      notify("The gap is a whole number of minutes from 5 to 720.", "info");
      return;
    }
    try {
      setGap(await call("underwater/set_dive_gap", { minutes }));
      setGapText(null);
      const d = await call("underwater/get_dive", { photo_id: photoId });
      setDive(d.photo_ids.length ? d.photo_ids : [photoId]);
      setByHand(false);
      await loadFixes(d.photo_ids);
      notify(`A dive is now photos with no gap longer than ${minutes} minutes: this one has ${plural(d.photo_ids.length, "photo")}.`, "done");
    } catch (e) {
      notify(`Changing the dive gap: ${editWords(e)}`, "error");
    }
  };

  const go = (step: number) => {
    const i = dive.indexOf(photoId) + step;
    if (i < 0 || i >= dive.length) {
      notify(dive.length === 1 ? "This dive has only this photo." : step < 0 ? "This is the first photo of the dive." : "This is the last photo of the dive.", "info");
      return;
    }
    setPhotoId(dive[i]);
  };

  const close = () => onClose([...changed.current], photoId);
  const onZoom = (dir: 1 | -1 | 0) => setZoom((z) => zoomStep(z, dir));
  const keys = useRef({ close, go, undo, toggleDepthMap, mode, onZoom });
  keys.current = { close, go, undo, toggleDepthMap, mode, onZoom };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (windowOver(".uw-view")) return;
      e.stopImmediatePropagation();
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
      const k = keys.current;
      const ctrl = e.ctrlKey || e.metaKey;
      let handled = true;
      if (ctrl && e.key.toLowerCase() === "z") void k.undo();
      else if (ctrl && (e.key === "+" || e.key === "=")) k.onZoom(1);
      else if (ctrl && (e.key === "-" || e.key === "_")) k.onZoom(-1);
      else if (ctrl && e.key === "0") k.onZoom(0);
      else if (ctrl) handled = false;
      else if (e.key === "Escape") k.close();
      else if (e.key === "ArrowLeft" && k.mode === "photo") k.go(-1);
      else if (e.key === "ArrowRight" && k.mode === "photo") k.go(1);
      else if (e.key.toLowerCase() === "m") void k.toggleDepthMap();
      else handled = false;
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // --- drawing ------------------------------------------------------------------------------
  const summary = photoStore.get(photoId);
  const name = summary?.file_name ?? `photo ${photoId}`;
  const checks = dive.filter((id) => fixes[id]?.needs_check);
  const touched = fixedInDive.filter((id) => fixes[id]?.touched_by_operator);
  const shown = mode === "photo" ? values : diveValues;

  const stage = () => {
    if (phase.kind === "checking") return <div className="ed-message">Getting the underwater fix ready…</div>;
    if (phase.kind === "error")
      return (
        <div className="ed-message error">
          <p>The underwater fix could not start: {phase.words}</p>
          <button className="btn" onClick={() => void start()}>
            Try again
          </button>
        </div>
      );
    if (phase.kind === "model")
      return (
        <div className="uw-first">
          {summary && <img className="uw-first-photo" src={photoImage(summary, "large")} alt={name} />}
          <div className="uw-first-card" role="region" aria-label="One download first">
            <strong>One download first</strong>
            <p>
              The underwater fix needs a helper file on this computer, once: {phase.model.name}, about {Math.round(phase.model.size_bytes / 1_000_000)} MB, free to use (
              {phase.model.licence} licence). It works out how far away things are in each photo, so far things get their colour back too.
            </p>
            <div className="uw-first-buttons">
              <button className="btn" onClick={() => onEditTools(photoId, [...changed.current])}>
                Not now
              </button>
              <button className="btn primary" onClick={() => void download()}>
                Download the helper file
              </button>
            </div>
          </div>
        </div>
      );
    if (phase.kind === "progress") {
      const pct = phase.total ? Math.round((100 * phase.done) / phase.total) : null;
      return (
        <div className="ed-message">
          <p>{phase.words}</p>
          <div className="ed-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined} aria-label={phase.words}>
            <span style={{ width: `${pct ?? 5}%` }} />
          </div>
          <p className="ed-hint">{phase.total ? `${phase.done} of ${phase.total}` : "Starting…"}</p>
        </div>
      );
    }
    if (mode === "dive")
      return (
        <div className={`uw-grid cols-${Math.min(4, Math.max(2, Math.ceil(Math.sqrt(dive.length))))}`}>
          {dive.map((id) => {
            const p = photoStore.get(id);
            const f = fixes[id];
            return (
              <button key={id} className={`uw-tile${id === photoId ? " on" : ""}`} onClick={() => openPhoto(id)} aria-label={`Touch up ${p?.file_name ?? `photo ${id}`}`}>
                {p ? look !== "edited" ? <OriginalThumb id={id} /> : <img src={photoImage(p, "medium")} alt="" /> : <span className="ed-hint">Loading…</span>}
                <span className="uw-tile-line">
                  <span>{p?.file_name ?? `Photo ${id}`}</span>
                  {f?.needs_check ? <span className="uw-check">Check this one</span> : f?.touched_by_operator ? <span className="accent">Touched up</span> : !f?.on ? <span className="muted">Fix off</span> : null}
                </span>
                {f?.needs_check && f.check_reason && <span className="ed-hint">{f.check_reason}</span>}
              </button>
            );
          })}
        </div>
      );
    if (depthMap)
      return "error" in depthMap ? (
        <div className="ed-message error">{depthMap.error}</div>
      ) : (
        <FitPicture src={depthUrl ?? depthMap.url} alt={`Depth map of ${name}`} zoom={zoom}>
          <span className="uw-legend" aria-label="Near is light, far is dark">
            Near <span className="uw-legend-bar" style={{ background: DEPTH_LEGEND }} /> Far
          </span>
        </FitPicture>
      );
    if (preview.error && !preview.picture) return <div className="ed-message error">The picture could not be drawn: {preview.error}</div>;
    if (!preview.picture) return <div className="ed-message">Drawing the photo…</div>;
    const fixed = (
      <FitPicture src={preview.picture.url} alt={`${name}, ${look === "original" ? "original" : "with the underwater fix"}`} zoom={zoom} label={look === "side" ? "Edited" : undefined}>
        {preview.drawing && <span className="ed-drawing">Drawing…</span>}
      </FitPicture>
    );
    if (look !== "side") return fixed;
    return (
      <div className="ed-side">
        <div className="ed-side-cell">
          {original.picture ? <FitPicture src={original.picture.url} alt={`${name}, original`} zoom={zoom} label="Original" /> : <div className="ed-message">Drawing the photo…</div>}
        </div>
        <div className="ed-side-cell">{fixed}</div>
      </div>
    );
  };

  // What you changed (this photo): every instruction, the fix with its water type.
  const changes: ChangeLine[] = (list?.edits ?? []).map((e) => {
    const w = changeWords(e, e.kind === "underwater" && !!fix?.touched_by_operator);
    return {
      key: `e${e.edit_id}`,
      ...w,
      remove: () =>
        e.kind === "underwater"
          ? removeFix()
          : void run(`Remove ${w.label}`, [photoId], async () => {
              await call("edits/remove_edit", { photo_id: photoId, edit_id: e.edit_id });
              return { changed: 1, failed: [] };
            }),
    };
  });
  const backToOriginal = () => {
    if (!list?.edits.length && !list?.quarter_turns) {
      notify("This photo has no changes; it already shows the original.", "info");
      return;
    }
    void run("Back to the original", [photoId], () => call("edits/delete_edits", { photo_ids: [photoId] }), () => "Back to the original. Undo brings your changes back.");
  };

  const ready = phase.kind === "ready";
  return (
    <div className="ed-view uw-view" role="dialog" aria-label="Underwater fix">
      <header className="ed-top">
        <BackToPhotos onBack={close} escHint />
        <strong className="ed-title">{mode === "dive" ? "Whole dive" : `Edit ${name}`}</strong>
        <span className="muted">
          {mode === "dive" ? [plural(dive.length, "photo"), where, byHand ? "chosen by you" : null].filter(Boolean).join(", ") : `${dive.indexOf(photoId) + 1} of ${dive.length}`}
        </span>
        <span className="ed-spacer" />
        <button className="btn" onClick={() => void undo()} title="Undo the last change (Ctrl+Z)">
          <Undo2 size={14} aria-hidden="true" /> Undo
        </button>
        {mode === "photo" && <ZoomButtons zoom={zoom} onZoom={onZoom} />}
        <div className="seg" role="group" aria-label="Show">
          {(mode === "photo" ? (["edited", "original", "side"] as const) : (["edited", "original"] as const)).map((l) => (
            <button key={l} className={look === l ? "on" : ""} aria-pressed={look === l} onClick={() => setLook(l)}>
              {l === "edited" ? "Edited" : l === "original" ? "Original" : "Side by side"}
            </button>
          ))}
        </div>
        <CloseButton onClose={close} />
      </header>
      <div className="ed-main">
        <div className="ed-stage">
          {mode === "photo" && ready && (
            <button className="ed-arrow left" aria-label="Previous photo" onClick={() => go(-1)}>
              <ChevronLeft size={20} aria-hidden="true" />
            </button>
          )}
          {stage()}
          {mode === "photo" && ready && (
            <button className="ed-arrow right" aria-label="Next photo" onClick={() => go(1)}>
              <ChevronRight size={20} aria-hidden="true" />
            </button>
          )}
        </div>
        <aside className="ed-panel">
          <button className="link ed-back" onClick={() => onEditTools(mode === "photo" ? photoId : dive[0], [...changed.current])}>
            <ChevronLeft size={14} aria-hidden="true" /> All edit tools
          </button>
          <div className="box">
            <div className="box-head">
              <span className="box-title ed-box-title">Underwater fix</span>
              <button className="link" onClick={removeFix}>
                {mode === "dive" ? "Remove from all" : "Remove"}
              </button>
            </div>
            <div className="box-body ed-col">
              <div className="seg ed-seg-wide" role="group" aria-label="Fix">
                <button className={mode === "photo" ? "on" : ""} onClick={() => (ready ? openPhoto(mode === "dive" ? dive[0] : photoId) : notify("The fix is still starting. Try again in a moment.", "info"))}>
                  This photo
                </button>
                <button className={mode === "dive" ? "on" : ""} onClick={() => (ready ? void toDive() : notify("The fix is still starting. Try again in a moment.", "info"))}>
                  Whole dive ({dive.length})
                </button>
              </div>
              {mode === "dive" && ready && <p>{plural(fixedInDive.length, "photo")} fixed, each one measured by itself.</p>}
              {mode === "dive" && checks.length > 0 && (
                <button className="ed-warn" onClick={() => openPhoto(checks[0])}>
                  <TriangleAlert size={14} aria-hidden="true" /> <span className="ed-grow">{plural(checks.length, "photo")} to check</span> <ChevronRight size={14} aria-hidden="true" />
                </button>
              )}
              {mode === "photo" && fix && !fix.on && ready && (
                <button className="btn primary wide" onClick={() => void addFix([photoId]).catch((e) => notify(editWords(e), "error"))}>
                  Turn the fix on for this photo
                </button>
              )}
              {mode === "photo" && fix?.needs_check && (
                <div className="ed-warn uw-check-box">
                  <span>Check this one: {(fix.check_reason ?? "the distance here is a guess").replace(/\.?$/, ".")} The depth map shows what the app saw.</span>
                  <button className="btn" onClick={() => void run("Looks right", [photoId], () => call("underwater/approve_underwater_checks", { photo_ids: [photoId] }))}>
                    Looks right
                  </button>
                </div>
              )}
              <span className="ed-label">Water type</span>
              <div className="seg ed-seg-wide" role="group" aria-label="Water type">
                {WATER.map((w) => (
                  <button key={w.type} className={shown.water_type === w.type ? "on" : ""} aria-pressed={shown.water_type === w.type} onClick={() => saveTouchup({ water_type: w.type })}>
                    {w.label}
                  </button>
                ))}
              </div>
              <p className="ed-hint">The wrong one looks purple.</p>
              {FIX_SLIDERS.map((s) => (
                <Slider
                  key={s.key}
                  label={s.label}
                  hint={s.hint}
                  value={shown[s.key]}
                  min={s.min}
                  max={100}
                  standard={mode === "photo" && fix?.measured ? fix.measured[s.key] : STANDARD_TOUCHUPS[s.key]}
                  words={s.words}
                  onMove={(v) => moveTouchup({ [s.key]: v })}
                  onSave={(v) => saveTouchup({ [s.key]: v })}
                />
              ))}
              {mode === "photo" && (
                <button className={`btn wide ed-left${depthMap ? " on" : ""}`} aria-pressed={!!depthMap} onClick={() => void toggleDepthMap()}>
                  <Layers size={14} aria-hidden="true" /> <span className="ed-grow">{depthMap ? "Hide depth map" : "Show depth map"}</span> <span className="kbd">M</span>
                </button>
              )}
              {mode === "dive" && touched.length > 0 && <p className="ed-hint">{keptOwnWords({ kept_own: touched.length })}</p>}
            </div>
          </div>
          {mode === "photo" && (
            <>
              <div className="box">
                <div className="box-head">
                  <span className="box-title ed-box-title">Light and colour</span>
                </div>
                <div className="box-body ed-col">
                  {LIGHT_SLIDERS.map((s) => (
                    <Slider
                      key={s.key}
                      label={s.label}
                      value={shown[s.key]}
                      min={-100}
                      max={100}
                      standard={0}
                      words={(v) => signed(v)}
                      onMove={(v) => moveTouchup({ [s.key]: v })}
                      onSave={(v) => saveTouchup({ [s.key]: v })}
                    />
                  ))}
                </div>
              </div>
              <button
                className="btn wide ed-apply"
                onClick={() => {
                  if (!needFixOn()) return;
                  if (dive.length < 2) {
                    notify("This dive has only this photo, so there is no rest of the dive to copy to.", "info");
                    return;
                  }
                  void run("Apply to the rest of the dive", dive, () => call("underwater/set_underwater_touchups_for_dive", { photo_id: photoId }), (r) =>
                    [`Copied to ${plural(r.changed, "photo")} of the dive.`, keptOwnWords(r)].filter(Boolean).join(" "),
                  );
                }}
              >
                Apply these touch-ups to the rest of the dive
              </button>
              <button
                className="btn wide"
                onClick={() => {
                  if (!needFixOn()) return;
                  if (!fix?.touched_by_operator) {
                    notify("This photo already uses what the app worked out.", "info");
                    return;
                  }
                  void run("Reset this photo", [photoId], () => call("underwater/restore_underwater_touchups", { photo_ids: [photoId] }));
                }}
              >
                Reset this photo
              </button>
              <ChangesBox changes={changes} onBackToOriginal={backToOriginal} />
            </>
          )}
          {mode === "dive" && gap !== null && (
            <div className="ed-hint">
              One dive is photos with no gap longer than {gap} minutes.{" "}
              {gapText === null ? (
                <button className="link" onClick={() => setGapText(String(gap))}>
                  Change
                </button>
              ) : (
                <span className="ed-gap">
                  <input aria-label="Longest gap in minutes" value={gapText} onChange={(e) => setGapText(e.target.value)} size={4} /> minutes{" "}
                  <button className="btn" onClick={() => void changeGap()}>
                    Use
                  </button>
                </span>
              )}
            </div>
          )}
          <p className="ed-hint">{busy ? `Working: ${busy}…` : "Changes are saved as you make them. Your original photo is never altered."}</p>
        </aside>
      </div>
      {mode === "photo" && dive.length > 1 && (
        <footer className="ed-strip">
          {dive.map((id) => {
            const p = photoStore.get(id);
            return (
              <button key={id} className={`ed-thumb${id === photoId ? " on" : ""}`} aria-label={p?.file_name ?? `Photo ${id}`} onClick={() => setPhotoId(id)}>
                {p && <img src={photoImage(p, "small")} alt="" />}
              </button>
            );
          })}
        </footer>
      )}
    </div>
  );
}

/** A dive photo as its original, drawn by the engine with no instructions. */
function OriginalThumb({ id }: { id: number }) {
  const [pic, setPic] = useState<Picture | null>(null);
  useEffect(() => {
    let live = true;
    let got: Picture | null = null;
    fetchPicture("edits/preview_edit", { photo_id: id, edits: [], size: "medium" })
      .then((p) => {
        got = p;
        if (live) setPic(p);
        else dropPicture(p);
      })
      .catch(() => undefined);
    return () => {
      live = false;
      dropPicture(got);
    };
  }, [id]);
  return pic ? <img src={pic.url} alt="" /> : <span className="ed-hint">Drawing…</span>;
}
