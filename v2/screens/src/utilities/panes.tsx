/**
 * The Utilities window's registry of right-hand panes: per utility, its settings (the options Run
 * now and Schedule pass on to the owner) and its preview. A utility not listed here gets the plain
 * pane: description, Run now, Schedule, last run.
 *
 * To add a utility's pane, add one entry to UTILITY_PANES:
 * - `full`: the owner's own pane (with its own Run now), shown whole, e.g. L4's FindSimilarUtility;
 *   the window still adds Schedule… and the last run.
 * - `Settings` / `Preview`: small components reading and setting the options.
 */
import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { call } from "../api/client";
import type { AuditPurgePreview, RenamePreview, RotationPreview, UtilityKey, WritePreview } from "../api/types";
import { FindSimilarUtility } from "../similar/FindSimilarUtility";

export type Options = Record<string, unknown>;

export interface PaneProps {
  options: Options;
  setOptions: (o: Options) => void;
  selectedIds: number[];
}

export interface FullPaneProps {
  selectedIds: number[];
  openImportHistory: () => void;
}

export interface UtilityPane {
  full?: (p: FullPaneProps) => ReactNode;
  Settings?: ComponentType<PaneProps>;
  Preview?: ComponentType<PaneProps>;
  /** Options before the operator changes anything. */
  defaults?: Options;
  /** Why Run now cannot go yet (checked when clicked; the button is never greyed out). */
  check?: (o: Options) => string | null;
}

/** Load a preview; null while loading, a string when it could not be worked out. */
function usePreview<T>(load: () => Promise<T>, key: string): T | string | null {
  const [value, setValue] = useState<T | string | null>(null);
  useEffect(() => {
    let live = true;
    setValue(null);
    load()
      .then((v) => live && setValue(v))
      .catch((e: unknown) => live && setValue(e instanceof Error ? e.message : "The preview could not be worked out."));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return value;
}

function PreviewFrame({ value, children }: { value: unknown; children: () => ReactNode }) {
  if (value === null) return <p className="muted">Working out the preview…</p>;
  if (typeof value === "string") return <p className="muted">Preview: {value}</p>;
  return <>{children()}</>;
}

const n = (x: number) => x.toLocaleString();

function RenamePreviewPane() {
  const p = usePreview<RenamePreview>(() => call("archive/preview_rename_archive_files", {}), "rename");
  return (
    <PreviewFrame value={p}>
      {() => {
        const v = p as RenamePreview;
        const all = v.files_to_rename + v.files_unchanged;
        return (
          <section className="ut-preview" aria-label="Preview">
            <p>
              <strong>Preview</strong> <span className="muted">{n(v.files_to_rename)} of {n(all)} files change name{v.sample.length ? " · a sample" : ""}</span>
            </p>
            <table className="ut-sample">
              <tbody>
                {v.sample.map((s) => (
                  <tr key={s.photo_id}>
                    <td className="mono">{s.old_name}</td>
                    <td className="muted">→</td>
                    <td className="mono">{s.new_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        );
      }}
    </PreviewFrame>
  );
}

function WritePreviewPane() {
  const p = usePreview<WritePreview>(() => call("filewriter/preview_write_to_files", { scope: { kind: "pending" } }), "write");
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
                {v.files ? `${n(v.files)} file${v.files === 1 ? "" : "s"} waiting to be written` : "Nothing is waiting to be written."}
                {v.videos ? `, ${n(v.videos)} of them videos` : ""}
                {v.sidecars ? ` (${n(v.sidecars)} get a sidecar)` : ""}
              </span>
            </p>
            {kinds.length > 0 && (
              <p className="muted">
                {kinds.map(([k, c]) => `${k.replace(/_/g, " ")}: ${n(c)}`).join(" · ")}
              </p>
            )}
          </section>
        );
      }}
    </PreviewFrame>
  );
}

const ROTATION_KINDS: { kind: "quarter_turns" | "straighten"; words: string }[] = [
  { kind: "quarter_turns", words: "Quarter turns (lossless)" },
  { kind: "straighten", words: "Straightening (saved at maximum quality)" },
];

function RotationSettings({ options, setOptions }: PaneProps) {
  const kinds = (options.kinds as string[] | undefined) ?? ["quarter_turns", "straighten"];
  const toggle = (k: string) => setOptions({ ...options, kinds: kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k] });
  return (
    <div className="ut-field">
      <span className="ut-label">Write</span>
      <div className="ut-choices">
        {ROTATION_KINDS.map((r) => (
          <label key={r.kind} className="check-line">
            <input type="checkbox" checked={kinds.includes(r.kind)} onChange={() => toggle(r.kind)} /> {r.words}
          </label>
        ))}
      </div>
    </div>
  );
}

function RotationPreviewPane({ options }: PaneProps) {
  const kinds = ((options.kinds as string[] | undefined) ?? ["quarter_turns", "straighten"]) as ("quarter_turns" | "straighten")[];
  const p = usePreview<RotationPreview>(
    () => (kinds.length ? call("edits/preview_apply_rotations", { kinds }) : Promise.reject(new Error("choose at least one kind"))),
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
                {n(v.files)} file{v.files === 1 ? "" : "s"} rewritten: {n(v.quarter_turns)} turned, {n(v.straightens)} straightened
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
        <input className="input" type="date" aria-label="Cutoff day" value={(options.cutoff as string) ?? ""} onChange={(e) => setOptions({ ...options, cutoff: e.target.value })} />
        <span className="muted">Run now first exports these entries to a file in the backup folder; once that has finished, Run now again removes them.</span>
      </div>
    </div>
  );
}

function PurgePreviewPane({ options }: PaneProps) {
  const cutoff = (options.cutoff as string) ?? "";
  const p = usePreview<AuditPurgePreview>(
    () => (cutoff ? call("audit/preview_purge_audit", { cutoff }) : Promise.reject(new Error("choose a day first"))),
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
                {n(v.changes)} audit entr{v.changes === 1 ? "y" : "ies"} and {n(v.import_log_rows)} import log row{v.import_log_rows === 1 ? "" : "s"} before {v.cutoff}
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
  const p = usePreview(() => call("albumexport/list_exported_albums", { page_size: 1 }), "exports");
  return (
    <PreviewFrame value={p}>
      {() => {
        const total = (p as { total?: number; items: unknown[] }).total ?? (p as { items: unknown[] }).items.length;
        return (
          <section className="ut-preview" aria-label="Preview">
            <p>
              <strong>Preview</strong> <span className="muted">{total ? `${n(total)} album${total === 1 ? "" : "s"} with export on` : "No album has export on."}</span>
            </p>
          </section>
        );
      }}
    </PreviewFrame>
  );
}

export const UTILITY_PANES: Partial<Record<UtilityKey, UtilityPane>> = {
  import_logs: {
    full: ({ openImportHistory }) => (
      <div className="ut-view">
        <p>Every import's log and totals are in Import history, with skipped, filtered and failed files.</p>
        <button className="btn primary" onClick={openImportHistory}>
          Open Import history
        </button>
      </div>
    ),
  },
  find_similar: { full: ({ selectedIds }) => <FindSimilarUtility selectedIds={selectedIds} /> },
  rename_archive_files: { Preview: RenamePreviewPane },
  write_to_files: { Preview: WritePreviewPane },
  apply_rotations: {
    Settings: RotationSettings,
    Preview: RotationPreviewPane,
    defaults: { kinds: ["quarter_turns", "straighten"] },
    check: (o) => ((o.kinds as string[] | undefined)?.length ? null : "Choose at least one kind of rotation to write."),
  },
  purge_audit: {
    Settings: PurgeSettings,
    Preview: PurgePreviewPane,
    check: (o) => (o.cutoff ? null : "Choose the day: entries older than it are exported, then removed."),
  },
  refresh_all_exports: { Preview: ExportsPreviewPane },
};
