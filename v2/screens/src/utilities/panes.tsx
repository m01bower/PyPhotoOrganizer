/**
 * The Utilities window's registry of right-hand panes: per utility, its settings (the options Run
 * now and Schedule pass on to the owner) and its preview. A utility not listed here gets the plain
 * pane: description, Run now, Schedule, last run.
 *
 * To add a utility's pane, add one entry to UTILITY_PANES:
 * - `full`: the owner's own pane (with its own Run now), shown whole, e.g. Import logs;
 *   the window still adds Schedule… and the last run.
 * - `Settings` / `Preview`: small components reading and setting the options.
 */
import { ArrowRight } from "lucide-react";
import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { call } from "../api/client";
import type {
  AuditPurgePreview,
  JobStatus,
  FilenameTemplate,
  RenamePreview,
  RotationPreview,
  SimilarSettings,
  UtilityKey,
  WritePreview,
} from "../api/types";
import { LastExportLine } from "../export/LastExport";
import { CheckLibraryPane } from "./CheckLibrary";
import { HowAlikeSlider } from "../similar/HowAlike";
import { useSetting } from "../settings/parts";
import { RotationWarning } from "./RotationWarning";
import { WatchedFoldersPane } from "./WatchedFolders";
import { useLibraryVersion } from "../state/changes";
import { useNotices } from "../state/notices";

export type Options = Record<string, unknown>;

export interface PaneProps {
  options: Options;
  setOptions: (o: Options) => void;
  selectedIds: number[];
}

export interface FullPaneProps {
  selectedIds: number[];
  openImportHistory: () => void;
  /** Close Utilities and open the Import window. */
  openImport?: () => void;
  /** The window's Run now (a full pane shows its own button). */
  runNow?: () => void;
  /** The utility's latest run. */
  job?: JobStatus | null;
  /** Read the utilities list again (after a change in the pane). */
  onChanged?: () => void;
}

export interface ReportPaneProps extends PaneProps {
  /** The utility's latest run. */
  job: JobStatus | null;
  /** Run now with these options. */
  start: (o: Options) => Promise<void>;
  onShowPhoto?: (photoId: number) => void;
}

export interface UtilityPane {
  full?: (p: FullPaneProps) => ReactNode;
  /** The pane runs the utility itself and shows its own report (Check my library): no Run now, no problems list. */
  Report?: ComponentType<ReportPaneProps>;
  /** A window that must be answered (Continue) before the utility runs or is scheduled (Apply rotations). */
  Confirm?: ComponentType<{ options: Options; onContinue: () => void; onCancel: () => void }>;
  Settings?: ComponentType<PaneProps>;
  Preview?: ComponentType<PaneProps>;
  /** Options before the operator changes anything. */
  defaults?: Options;
  /** Why Run now cannot go yet (checked when clicked; the button is never greyed out). */
  check?: (o: Options) => string | null;
}

/** Load a preview, and again when the library changes (the one shown stays until the new one comes); null while
 * loading the first time, a string when it could not be worked out. */
function usePreview<T>(load: () => Promise<T>, key: string): T | string | null {
  const [value, setValue] = useState<T | string | null>(null);
  const version = useLibraryVersion("photos", "marks", "albums", "settings", "copies");
  useEffect(() => setValue(null), [key]);
  useEffect(() => {
    let live = true;
    load()
      .then((v) => live && setValue(v))
      .catch(
        (e: unknown) =>
          live &&
          setValue(
            e instanceof Error
              ? e.message
              : "The preview could not be worked out.",
          ),
      );
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, version]);
  return value;
}

function PreviewFrame({
  value,
  children,
}: {
  value: unknown;
  children: () => ReactNode;
}) {
  if (value === null) return <p className="muted">Working out the preview…</p>;
  if (typeof value === "string")
    return <p className="muted">Preview: {value}</p>;
  return <>{children()}</>;
}

const n = (x: number) => x.toLocaleString();

/** The archive name templates offered as choices; any other template shows as "Your own". */
export const NAME_TEMPLATES: { template: string; words: string }[] = [
  {
    template: "{year}-{month}-{day}-{hour}{minute}{second}",
    words: "Date and time",
  },
  {
    template: "{year}-{month}-{day}-{hour}{minute}{second}_{original_name}",
    words: "Date, time and original name",
  },
  { template: "{original_name}", words: "Keep the original name" },
];

/** Rename archive files: the template (saved at once, archive.set_filename_template) and its preview. */
function RenameSettings() {
  const { fail } = useNotices();
  const [current, setCurrent] = useState<string | null>(null);
  useEffect(() => {
    call("archive/get_filename_template", {})
      .then((t: FilenameTemplate) => setCurrent(t.template))
      .catch((e) => fail(e, "Reading the name template"));
  }, [fail]);
  const choose = async (template: string) => {
    try {
      const t = await call("archive/set_filename_template", { template });
      setCurrent(t.template);
    } catch (e) {
      fail(e, "Changing the name template");
    }
  };
  const own =
    current !== null && !NAME_TEMPLATES.some((t) => t.template === current);
  return (
    <>
      <div className="ut-field ut-rule">
        <span className="ut-label">Template</span>
        <div className="ut-radios" role="radiogroup" aria-label="Template">
          {NAME_TEMPLATES.map((t) => (
            <label key={t.template} className="check-line">
              <input
                type="radio"
                name="ut-template"
                checked={current === t.template}
                onChange={() => void choose(t.template)}
              />{" "}
              {t.words}
            </label>
          ))}
          {own && (
            <label className="check-line">
              <input type="radio" name="ut-template" checked readOnly /> Your own
              pattern, written in Settings › General
            </label>
          )}
        </div>
      </div>
      {current !== null && <RenamePreviewPane template={current} />}
    </>
  );
}

const SAMPLE_ROWS = 8;

function RenamePreviewPane({ template }: { template: string }) {
  const p = usePreview<RenamePreview>(
    () => call("archive/preview_rename_archive_files", {}),
    `rename:${template}`,
  );
  return (
    <PreviewFrame value={p}>
      {() => {
        const v = p as RenamePreview;
        const all = v.files_to_rename + v.files_unchanged;
        return (
          <section className="ut-preview" aria-label="Preview">
            <p>
              <strong>Preview</strong>{" "}
              <span className="muted">
                {n(v.files_to_rename)} of {n(all)} files change name
                {v.sample.length ? " · a sample" : ""}
              </span>
            </p>
            {!v.files_to_rename && (
              <p className="muted">
                {all
                  ? "Every file already has its name from this template, so there is nothing to rename. Choose another template to see what would change."
                  : "There are no files in the archive yet."}
              </p>
            )}
            {v.sample.length > 0 && <table className="ut-sample">
              <tbody>
                {v.sample.slice(0, SAMPLE_ROWS).map((s) => (
                  <tr key={s.photo_id}>
                    <td className="mono">{s.old_name}</td>
                    <td className="muted ut-arrow">
                      <ArrowRight size={13} aria-label="becomes" />
                    </td>
                    <td className="mono">{s.new_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>}
          </section>
        );
      }}
    </PreviewFrame>
  );
}

const SHOT_WINDOWS: { value: 2 | 10 | 60 | 120 | 600; words: string }[] = [
  { value: 2, words: "2 seconds" },
  { value: 10, words: "10 seconds (standard)" },
  { value: 60, words: "1 minute" },
  { value: 120, words: "2 minutes" },
  { value: 600, words: "10 minutes" },
];

/** Find similar photos: where to look (the options start_utility passes on to L4), and how alike shots must be
 * to go together (similar.update_similar_settings: the same settings as Settings › Import). */
function SimilarSettingsPane({ options, setOptions, selectedIds }: PaneProps) {
  const scope = (options.scope as string | undefined) ?? "archive";
  const set = (o: Options) => setOptions({ ...options, ...o });
  const similar = useSetting<SimilarSettings>(() => call("similar/get_similar_settings", {}), "Reading the similar-photo settings");
  const change = (changes: Partial<SimilarSettings>) => void similar.save(() => call("similar/update_similar_settings", { changes }));
  return (
    <>
    <div className="ut-field ut-rule">
      <span className="ut-label">How alike</span>
      <HowAlikeSlider bits={similar.value?.threshold_bits ?? null} onPick={(bits) => change({ threshold_bits: bits })} />
    </div>
    <div className="ut-field ut-rule">
      <span className="ut-label">Taken within</span>
      <div className="ut-radios" role="radiogroup" aria-label="Shots taken within">
        {SHOT_WINDOWS.map((w) => (
          <label key={w.value} className="check-line">
            <input type="radio" name="ut-window" checked={similar.value?.time_window_seconds === w.value} onChange={() => change({ time_window_seconds: w.value })} /> {w.words}
          </label>
        ))}
      </div>
    </div>
    <div className="ut-field ut-rule">
      <span className="ut-label">Look in</span>
      <div className="ut-radios" role="radiogroup" aria-label="Look in">
        <label className="check-line">
          <input
            type="radio"
            name="ut-scope"
            checked={scope === "archive"}
            onChange={() => set({ scope: "archive", photo_ids: undefined })}
          />{" "}
          Whole archive
        </label>
        <label className="check-line">
          <input
            type="radio"
            name="ut-scope"
            checked={scope === "date_range"}
            onChange={() => set({ scope: "date_range", photo_ids: undefined })}
          />{" "}
          Photos taken from
          <input
            className="input ut-date"
            type="date"
            aria-label="From"
            value={(options.date_from as string) ?? ""}
            onChange={(e) =>
              set({ scope: "date_range", date_from: e.target.value })
            }
          />
          to
          <input
            className="input ut-date"
            type="date"
            aria-label="To"
            value={(options.date_to as string) ?? ""}
            onChange={(e) =>
              set({ scope: "date_range", date_to: e.target.value })
            }
          />
        </label>
        <label className="check-line">
          <input
            type="radio"
            name="ut-scope"
            checked={scope === "photos"}
            onChange={() => set({ scope: "photos", photo_ids: selectedIds })}
          />{" "}
          The {selectedIds.length.toLocaleString()} selected photo
          {selectedIds.length === 1 ? "" : "s"}
        </label>
      </div>
    </div>
    </>
  );
}

function similarCheck(o: Options): string | null {
  if (o.scope === "date_range" && (!o.date_from || !o.date_to))
    return "Choose both days of the date range, or look in the whole archive.";
  if (o.scope === "date_range" && String(o.date_from) > String(o.date_to))
    return "The first day comes after the last day; swap them.";
  if (o.scope === "photos" && !(o.photo_ids as number[] | undefined)?.length)
    return "No photos are selected. Close this window, select photos in Photos, and open Utilities again.";
  return null;
}

/** What waits to be written, in plain words (the engine's WriteKind). */
const WRITE_WORDS: Record<string, string> = {
  tags: "tags",
  rating: "stars",
  colour_label: "colour labels",
  date: "dates",
  orientation: "turned photos",
  favourite: "favourites",
  albums: "albums",
  original_folder: "the folder each came from",
  photo_id: "the app's own number for each photo",
  edits: "edits",
  gps: "places",
  title_caption: "titles and captions",
};

function WritePreviewPane() {
  const p = usePreview<WritePreview>(
    () =>
      call("filewriter/preview_write_to_files", { scope: { kind: "pending" } }),
    "write",
  );
  return (
    <PreviewFrame value={p}>
      {() => {
        const v = p as WritePreview;
        const kinds = Object.entries(v.by_kind).filter(([, c]) => c > 0);
        return (
          <section className="ut-preview" aria-label="Preview">
            <p>
              <strong>Preview</strong>{" "}
              <span className="muted">
                {v.files
                  ? `${n(v.files)} file${v.files === 1 ? "" : "s"} waiting to be written`
                  : "Nothing is waiting to be written."}
                {v.videos ? `, ${n(v.videos)} of them videos` : ""}
                {v.sidecars ? ` (${n(v.sidecars)} get a notes file beside them)` : ""}
              </span>
            </p>
            {kinds.length > 0 && (
              <p className="muted">
                {kinds
                  .map(([k, c]) => `${WRITE_WORDS[k] ?? "other details"}: ${n(c)}`)
                  .join(" · ")}
              </p>
            )}
          </section>
        );
      }}
    </PreviewFrame>
  );
}

const ROTATION_KINDS: {
  kind: "quarter_turns" | "straighten";
  words: string;
}[] = [
  { kind: "quarter_turns", words: "Quarter turns (no loss of quality)" },
  { kind: "straighten", words: "Straightening (saved at maximum quality)" },
];

function RotationSettings({ options, setOptions }: PaneProps) {
  const kinds = (options.kinds as string[] | undefined) ?? [
    "quarter_turns",
    "straighten",
  ];
  const toggle = (k: string) =>
    setOptions({
      ...options,
      kinds: kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k],
    });
  return (
    <div className="ut-field">
      <span className="ut-label">Write</span>
      <div className="ut-choices">
        {ROTATION_KINDS.map((r) => (
          <label key={r.kind} className="check-line">
            <input
              type="checkbox"
              checked={kinds.includes(r.kind)}
              onChange={() => toggle(r.kind)}
            />{" "}
            {r.words}
          </label>
        ))}
      </div>
    </div>
  );
}

function RotationPreviewPane({ options }: PaneProps) {
  const kinds = ((options.kinds as string[] | undefined) ?? [
    "quarter_turns",
    "straighten",
  ]) as ("quarter_turns" | "straighten")[];
  const p = usePreview<RotationPreview>(
    () =>
      kinds.length
        ? call("edits/preview_apply_rotations", { kinds })
        : Promise.reject(new Error("choose at least one kind")),
    kinds.join(","),
  );
  return (
    <PreviewFrame value={p}>
      {() => {
        const v = p as RotationPreview;
        return (
          <section className="ut-preview" aria-label="Preview">
            <p>
              <strong>Preview</strong>{" "}
              <span className="muted">
                {n(v.files)} file{v.files === 1 ? "" : "s"} rewritten:{" "}
                {n(v.quarter_turns)} turned, {n(v.straightens)} straightened
              </span>
            </p>
          </section>
        );
      }}
    </PreviewFrame>
  );
}

function PurgeSettings({ options, setOptions }: PaneProps) {
  return (
    <div className="ut-field">
      <span className="ut-label">Older than</span>
      <div className="ut-choices">
        <input
          className="input"
          type="date"
          aria-label="Cutoff day"
          value={(options.cutoff as string) ?? ""}
          onChange={(e) => setOptions({ ...options, cutoff: e.target.value })}
        />
        <span className="muted">
          Run now first exports these entries to a file in the backup folder;
          once that has finished, Run now again removes them.
        </span>
      </div>
    </div>
  );
}

function PurgePreviewPane({ options }: PaneProps) {
  const cutoff = (options.cutoff as string) ?? "";
  const p = usePreview<AuditPurgePreview>(
    () =>
      cutoff
        ? call("audit/preview_purge_audit", { cutoff })
        : Promise.reject(new Error("choose a day first")),
    cutoff,
  );
  return (
    <PreviewFrame value={p}>
      {() => {
        const v = p as AuditPurgePreview;
        return (
          <section className="ut-preview" aria-label="Preview">
            <p>
              <strong>Preview</strong>{" "}
              <span className="muted">
                {n(v.changes)} recorded change{v.changes === 1 ? "" : "s"} and{" "}
                {n(v.import_log_rows)} line{v.import_log_rows === 1 ? "" : "s"} of
                import history before {v.cutoff}
                {v.oldest ? `; the oldest from ${v.oldest.slice(0, 10)}` : ""}
              </span>
            </p>
          </section>
        );
      }}
    </PreviewFrame>
  );
}

function ExportsPreviewPane() {
  const p = usePreview(
    () => call("albumexport/list_exported_albums", { page_size: 1 }),
    "exports",
  );
  return (
    <PreviewFrame value={p}>
      {() => {
        const total =
          (p as { total?: number; items: unknown[] }).total ??
          (p as { items: unknown[] }).items.length;
        return (
          <section className="ut-preview" aria-label="Preview">
            <p>
              <strong>Preview</strong>{" "}
              <span className="muted">
                {total
                  ? `${n(total)} album${total === 1 ? "" : "s"} with export on`
                  : "No album has export on."}
              </span>
            </p>
            <LastExportLine />
          </section>
        );
      }}
    </PreviewFrame>
  );
}

/** Why Import cannot run from here: it runs from the Import window, which keeps its sources. */
export const IMPORT_HERE_WORDS =
  "Import runs from the Import window: tick the sources there and click Import photos, or Run overnight… to schedule it.";

export const UTILITY_PANES: Partial<Record<UtilityKey, UtilityPane>> = {
  import: {
    full: ({ openImport }) => (
      <div className="ut-view">
        <p>
          Import copies new photos from your folders, cards and phones into the archive. The sources, what to skip and
          Copy or Move are chosen in the Import window; Run overnight… there schedules it.
        </p>
        <button
          className="btn primary"
          onClick={() => (openImport ? openImport() : window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.import" })))}
        >
          Open Import…
        </button>
      </div>
    ),
    check: (o) => ((o.sources as unknown[] | undefined)?.length ? null : IMPORT_HERE_WORDS),
  },
  watched_folders: {
    full: (p) => <WatchedFoldersPane runNow={p.runNow} job={p.job ?? null} openImportHistory={p.openImportHistory} />,
  },
  import_logs: {
    full: ({ openImportHistory }) => (
      <div className="ut-view">
        <p>
          Every import's log and totals are in Import history, with skipped,
          filtered and failed files.
        </p>
        <button className="btn primary" onClick={openImportHistory}>
          Open Import history
        </button>
      </div>
    ),
  },
  find_similar: {
    Settings: SimilarSettingsPane,
    defaults: { scope: "archive" },
    check: similarCheck,
  },
  rename_archive_files: { Settings: RenameSettings },
  write_to_files: { Preview: WritePreviewPane },
  check_archive: { Report: CheckLibraryPane },
  apply_rotations: {
    Confirm: RotationWarning,
    Settings: RotationSettings,
    Preview: RotationPreviewPane,
    defaults: { kinds: ["quarter_turns", "straighten"] },
    check: (o) =>
      (o.kinds as string[] | undefined)?.length
        ? null
        : "Choose at least one kind of rotation to write.",
  },
  purge_audit: {
    Settings: PurgeSettings,
    Preview: PurgePreviewPane,
    check: (o) =>
      o.cutoff
        ? null
        : "Choose the day: entries older than it are exported, then removed.",
  },
  refresh_all_exports: { Preview: ExportsPreviewPane },
};
