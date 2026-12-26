/**
 * The one way every screen learns that something changed: photos, marks, albums, settings, the
 * folders photos come from, disks, or backups and exports.
 *
 * Nobody has to announce a change. The API client reports every call that worked (`noteCall`), and
 * this file knows from the call's name what it can have changed; a change made by a background job
 * counts when the job ends (seen by the screen that follows it, or by `useJobWatch`, which looks for
 * jobs nobody follows: a scheduled import, a watched folder). Other windows of the app hear it too.
 *
 * A screen listens in one of two ways:
 * - `useLibraryVersion("photos", …)` gives a number to add to the list of an effect that reads data:
 *   it goes up when one of these things changed, and the effect reads again;
 * - `useLibraryChanges(topics, fn)` calls `fn` with what changed, for a screen that does more than read again.
 *
 * Small events stay small: changes close together arrive as one, and a mark (stars, a favourite) is
 * only "marks": counts read again, the photo grid does not.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { JobStatus } from "../api/types";

export type Topic =
  | "photos" // which photos there are, where they are, or what is known about them (dates, places, tags)
  | "marks" // stars, colours, favourites, Red X, edits: counts change, the list of photos does not load again
  | "albums" // albums, saved filters and what is in them
  | "settings" // settings, features, people, holidays, keys, schedules
  | "sources" // where photos are imported from, and the watched folders
  | "storage" // the disks and folders of the library
  | "copies"; // backups, exports and check-outs

const ALL: readonly Topic[] = ["photos", "marks", "albums", "settings", "sources", "storage", "copies"];

/** Calls that only read, whatever their module. */
const READS = /^(get|list|find|preview|check)_/;

/** Calls whose change comes later, when the job they start ends. */
const STARTS_JOB = new Set([
  "archive/approve_waiting_photos",
  "archive/reject_waiting_photos",
  "jobs/resume_job",
  "storage/undo_move_into_standard_layout",
]);

/** What one function changes, where its module's answer below does not fit. */
const BY_CALL: Record<string, readonly Topic[]> = {
  "filters/create_viewer_tab": [],
  "filters/update_viewer_tab": [],
  "filters/delete_viewer_tab": [],
  "filters/create_saved_filter": ["albums"],
  "filters/create_saved_filter_copy": ["albums"],
  "filters/update_saved_filter": ["albums"],
  "filters/delete_saved_filter": ["albums"],
  "albums/create_album_draft": [],
  "albums/add_album_draft_change": [],
  "albums/remove_album_draft_change": [],
  "albums/delete_album_draft": [],
  "archive/set_filename_template": ["settings"],
  "archive/set_photo_owner": ["photos"],
  "dates/create_score_profile": ["settings"],
  "dates/delete_score_profile": ["settings"],
  "dates/set_score_weights": ["settings"],
  "edits/set_iphone_edits_choice": ["settings"],
  "ratings/add_tags": ["photos"],
  "ratings/remove_tags": ["photos"],
  "ratings/set_photo_text": ["photos"],
  "ratings/delete_red_x_photos": ["photos"],
  "ratings/undo_last_apply": ["photos"],
  "ratings/set_colour_label_names": ["settings"],
  "settings/set_feature": ["settings", "photos", "albums"],
  "settings/update_screen_choices": [], // this computer's own look; other windows hear of it by themselves (choices.ts)
  "merge/restore_standard_duplicate_rules": ["settings"],
  "merge/set_duplicate_rules": ["settings"],
  "places/create_saved_place": ["settings"],
  "places/update_saved_place": ["settings"],
  "places/delete_saved_place": ["settings"],
  "places/delete_map_area": ["storage"],
  "copies/update_photo_filter_settings": ["settings"],
  "copies/set_small_pictures_kept": ["photos"],
  "checkout/approve_check_in": ["photos", "copies"],
  "checkout/reject_check_in": ["photos", "copies"],
  "checkout/approve_new_version": ["photos", "copies"],
  "checkout/set_sidecar_formats": ["settings"],
  "images/set_thumbnail_cache_limit": ["settings"],
  "imports/set_file_endings": ["settings"],
  "imports/set_import_speed": ["settings"],
  "imports/set_sidecar_extensions": ["settings"],
  "imports/set_skipped_folder_names": ["settings"],
};

const BY_MODULE: Record<string, readonly Topic[]> = {
  albumexport: ["copies"],
  albums: ["albums"],
  archive: ["photos"],
  audit: ["settings"],
  backup: ["copies"],
  checkout: ["copies"],
  copies: ["settings"],
  dates: ["photos"],
  edits: ["marks"],
  filters: ["settings"],
  images: ["settings"],
  imports: ["sources"],
  jobs: [],
  merge: ["photos"],
  migration: ALL,
  places: ["photos"],
  ratings: ["marks"],
  review: ["photos"],
  settings: ["settings"],
  similar: ["settings"],
  storage: ["storage"],
  underwater: ["marks"],
  utilities: ["settings"],
  vault: ["photos"],
  voice: ["settings"],
};

/** Jobs that leave the photos as they are. Any other job that ends counts as "everything about photos changed". */
const BY_JOB: Record<string, readonly Topic[]> = {
  backup_database: ["copies"],
  backup_check: ["copies"],
  backup_restore: ["copies"],
  check_archive: ["copies"],
  export_audit: ["settings"],
  purge_audit: ["settings"],
  export_photos: ["copies"],
  export_album: ["copies"],
  rebuild_album: ["copies"],
  map_download: ["storage"],
  underwater_model_download: ["settings"],
  voice_model_download: ["settings"],
  refresh_album: ["albums"],
  write_to_files: ["copies"], // the files on disk now say what the library said already
  import: ["photos", "albums", "sources", "storage"],
  auto_import: ["photos", "albums", "sources", "storage"],
};
const PHOTO_JOB: readonly Topic[] = ["photos", "albums", "storage"];

/** What this call changed; nothing for a call that reads or only starts a job. */
export function changedBy(fn: string): readonly Topic[] {
  const [module, name] = fn.split("/");
  if (READS.test(name) || STARTS_JOB.has(fn)) return [];
  if (name.startsWith("start_") && fn !== "dates/start_library_fix") return [];
  return BY_CALL[fn] ?? BY_MODULE[module] ?? ALL;
}

export function changedByJob(jobType: string): readonly Topic[] {
  return BY_JOB[jobType] ?? PHOTO_JOB;
}

// --- telling the listeners ------------------------------------------------------------------

/** Changes this close together reach a screen as one. */
export const SETTLE_MS = 250;
/** While changes keep coming (a slider, a burst of small jobs) a screen still reads again this often. */
export const LONGEST_WAIT_MS = 2000;

type Listener = (topics: readonly Topic[]) => void;
const listeners = new Set<Listener>();
/** The same app open in another window of this browser hears of a change through this storage key. */
const OTHER_WINDOWS = "pyphoto.changed";
let count = 0;

function tell(topics: readonly Topic[]): void {
  if (topics.length) [...listeners].forEach((l) => l(topics));
}

/** Say that something changed. Screens do not need this: the API client and the job watch call it. */
export function signalChange(topics: readonly Topic[]): void {
  if (!topics.length) return;
  tell(topics);
  try {
    localStorage.setItem(OTHER_WINDOWS, JSON.stringify({ n: `${Date.now()}.${++count}`, topics }));
  } catch {
    /* no storage here: this window still knows */
  }
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (e) => {
    if (e.key !== OTHER_WINDOWS || !e.newValue) return;
    try {
      const { topics } = JSON.parse(e.newValue) as { topics: Topic[] };
      // this window drew nothing of a star or a turn given in another one: its photos are read again
      tell(topics.includes("marks") ? [...new Set<Topic>([...topics, "photos"])] : topics);
    } catch {
      /* not ours */
    }
  });
}

/** Call `fn` with what changed, once per burst. Returns `handled`: a screen that has just read everything
 * again itself says so, and the burst already waiting is not read a second time; with topics, only when the burst
 * is about nothing else. */
export function useLibraryChanges(topics: readonly Topic[], fn: (changed: ReadonlySet<Topic>) => void): (...only: Topic[]) => void {
  const latest = useRef(fn);
  latest.current = fn;
  const want = topics.join(" ");
  const waiting = useRef<{ topics: Set<Topic>; since: number; timer?: ReturnType<typeof setTimeout> }>({ topics: new Set(), since: 0 });
  const handled = useCallback((...only: Topic[]) => {
    if (only.length && [...waiting.current.topics].some((t) => !only.includes(t))) return;
    clearTimeout(waiting.current.timer);
    waiting.current = { topics: new Set(), since: 0 };
  }, []);
  useEffect(() => {
    const wanted = new Set(want.split(" "));
    const hear: Listener = (changed) => {
      const mine = changed.filter((t) => wanted.has(t));
      if (!mine.length) return;
      const w = waiting.current;
      if (!w.topics.size) w.since = Date.now();
      mine.forEach((t) => w.topics.add(t));
      clearTimeout(w.timer);
      w.timer = setTimeout(
        () => {
          const all = w.topics;
          handled();
          latest.current(all);
        },
        Math.max(0, Math.min(SETTLE_MS, w.since + LONGEST_WAIT_MS - Date.now())),
      );
    };
    listeners.add(hear);
    return () => {
      listeners.delete(hear);
      handled();
    };
  }, [want, handled]);
  return handled;
}

/** A number that goes up when one of these things changed: add it to the list of the effect that reads them. */
export function useLibraryVersion(...topics: Topic[]): number {
  const [version, setVersion] = useState(0);
  useLibraryChanges(topics, () => setVersion((v) => v + 1));
  return version;
}

// --- jobs -----------------------------------------------------------------------------------

const BUSY = new Set(["queued", "running", "cancelling"]);
const ENDED = new Set(["succeeded", "failed", "cancelled"]);
/** How often to look for jobs: often while one runs, rarely otherwise. */
export const LOOK_BUSY_MS = 2000;
export const LOOK_IDLE_MS = 15000;

/** Jobs seen at work, and jobs whose end was told already. */
const busy = new Set<number>();
const told = new Set<number>();
/** The newest job there was when the app opened: an older one that has ended is not news. null until the first look. */
let oldest: number | null = null;
let lookSoon: (() => void) | null = null;

function noteJob(job: Pick<JobStatus, "job_id" | "type" | "state">, followed: boolean): void {
  if (BUSY.has(job.state)) {
    busy.add(job.job_id);
    told.delete(job.job_id); // started again (Resume)
    return;
  }
  if (!ENDED.has(job.state) || told.has(job.job_id)) return;
  const news = busy.delete(job.job_id) || (oldest === null ? followed : job.job_id > oldest);
  if (!news) return;
  told.add(job.job_id);
  signalChange(changedByJob(job.type));
}

/** The API client reports every call that worked, with its answer. */
export function noteCall(fn: string, result: unknown): void {
  if (fn === "jobs/get_job" || fn === "jobs/resume_job") noteJob(result as JobStatus, true);
  if (fn === "jobs/get_job") return;
  if (fn === "jobs/list_jobs") return (result as { items?: JobStatus[] } | null)?.items?.forEach((j) => noteJob(j, false));
  const name = fn.slice(fn.indexOf("/") + 1);
  if (READS.test(name)) return;
  signalChange(changedBy(fn));
  lookSoon?.(); // it may have started a job
}

type ListJobs = () => Promise<{ items: JobStatus[] }>;

/** Watch the engine's jobs for as long as the main window is open, so the end of any job reaches every
 * screen, whoever started it. `listJobs` asks for the newest jobs. */
export function useJobWatch(listJobs: ListJobs): void {
  const ask = useRef(listJobs);
  ask.current = listJobs;
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let looking = false;
    oldest = null;
    busy.clear();
    told.clear();
    const next = (ms: number) => {
      clearTimeout(timer);
      if (live) timer = setTimeout(() => void look(), ms);
    };
    const look = async () => {
      if (looking) return next(SETTLE_MS);
      looking = true;
      let wait = LOOK_IDLE_MS;
      try {
        const { items } = await ask.current(); // the client has told noteCall about each of them
        if (!live) return;
        oldest ??= Math.max(0, ...items.map((j) => j.job_id));
        if (items.some((j) => BUSY.has(j.state))) wait = LOOK_BUSY_MS;
      } catch {
        /* the engine is busy or gone: look again later */
      } finally {
        looking = false;
      }
      next(wait);
    };
    lookSoon = () => next(SETTLE_MS);
    void look();
    return () => {
      live = false;
      clearTimeout(timer);
      lookSoon = null;
      oldest = null;
    };
  }, []);
}
