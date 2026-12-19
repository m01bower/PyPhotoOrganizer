/**
 * Import history (Spec 7, Import window): past imports, each with a green "Safe to delete the
 * originals" line when every file has a checked copy. Totals link to the photos. The file list can
 * be searched and filtered (including copies), with Try again on failed files and Import anyway on
 * files the photo filter left out.
 */
import { useCallback, useEffect, useState } from "react";
import { CircleCheck, Image, Search, TriangleExclamationPoint, Upload } from "lucide-react";
import { makeFilter } from "../api/filters";
import { call, callAll } from "../api/client";
import type { FileStatus, Filter, ImportFile, ImportSession, ImportTotals, JobStatus } from "../api/types";
import { useNotices } from "../state/notices";
import { originalsNote } from "./result";
import { sessionFilter } from "./Running";
import { plural, rateWords, tookWords, whenWords } from "./words";
import { EXPORTED_RESULT, EXPORTED_WHY, KEEP_VERSION, keepAsNewVersion } from "./exported";

type Show = "all" | "added" | "waiting" | "copies" | "skipped" | "filtered" | "problems" | "rejected";

const SHOWS: { key: Show; label: string; status?: FileStatus; failed?: boolean }[] = [
  { key: "all", label: "All" },
  { key: "added", label: "Added", status: "Archived" },
  { key: "waiting", label: "Waiting", status: "Queued" },
  { key: "copies", label: "Copies and already in the archive", status: "NotKept" },
  { key: "filtered", label: "Left out", status: "Filtered" },
  { key: "skipped", label: "Skipped", status: "Skipped" },
  { key: "rejected", label: "Rejected", status: "Rejected" },
  { key: "problems", label: "Problems", failed: true },
];

const PAGE = 200;

/** How many files each Show choice holds, from the import's totals. */
function showCount(key: Show, t: ImportTotals): number {
  switch (key) {
    case "all":
      return t.found;
    case "added":
      return t.added;
    case "waiting":
      return t.waiting;
    case "copies":
      return t.already_in_archive + t.copies_in_import;
    case "filtered":
      return t.filtered;
    case "skipped":
      return t.skipped + t.unpaired;
    case "rejected":
      return t.rejected;
    case "problems":
      return t.failed;
  }
}

/** Where the file went: the archive's date folder, staging, or not copied. */
export function wentWords(f: ImportFile): string {
  if (!f.went_to) return f.status === "Staged" && !f.problem ? "Not yet" : "Not copied";
  return f.status === "Queued" ? `Staging: ${f.went_to}` : f.went_to;
}

const KEEP_WORDS: Record<string, string> = {
  best_own_date: "the kept copy has the better date",
  most_metadata: "the kept copy has more details",
  only_copy: "",
  operator: "you kept another copy",
};

export function resultWords(f: ImportFile): string {
  if (f.problem) return "Problem";
  switch (f.status) {
    case "Archived":
      return "Added";
    case "Queued":
      return "Waiting for approval";
    case "Approved":
      return "Approved";
    case "NotKept":
      if (f.exported) return EXPORTED_RESULT[f.exported];
      return f.already_in_archive ? "Already in the archive" : "Copy, not kept";
    case "Filtered":
      return "Left out";
    case "Skipped":
      return "Skipped";
    case "Unpaired":
      return "Notes file without a photo";
    case "Rejected":
      return "Rejected";
    default:
      return "Being imported";
  }
}

/** The photo filter's reasons (copies: ImportStaging.filter_reason) in plain words. */
const FILTER_WORDS: Record<string, string> = {
  filename_pattern: "Its name looks like an icon or thumbnail",
  file_size_too_small: "Smaller than the smallest file size",
  dimensions_out_of_range: "Too small or too large to be a photo",
  small_square_icon: "A small square, most likely an icon",
  missing_exif_data: "No camera details, and they are required",
};

function whyWords(f: ImportFile): string {
  if (f.problem) return f.problem;
  if (f.filter_reason) return FILTER_WORDS[f.filter_reason] ?? f.filter_reason.replace(/_/g, " ");
  if (f.status === "NotKept" && f.exported) return EXPORTED_WHY[f.exported];
  if (f.status === "NotKept") return f.already_in_archive ? "Exactly the same as a photo in the archive" : (KEEP_WORDS[f.keep_reason ?? ""] ?? "");
  if (f.status === "Skipped") return "Not a photo or video the app reads";
  return "";
}

/** The last two folders of a path: "Camera Uploads › Shared". The whole path is in the tooltip. */
export function shortFolder(folder: string): string {
  const parts = folder.split(/[\\/]/).filter(Boolean);
  return parts.slice(-2).join(" › ") || folder;
}

function stateWords(s: ImportSession): { text: string; tone: string } {
  switch (s.state) {
    case "waiting_for_approval":
      return { text: `${plural(s.totals.waiting, "photo")} waiting for approval`, tone: "amber" };
    case "finished":
      return s.totals.failed ? { text: `Finished, ${plural(s.totals.failed, "problem")}`, tone: "red" } : { text: "Finished", tone: "green" };
    case "running":
      return { text: "Running", tone: "accent" };
    case "paused":
      return { text: "Paused", tone: "amber" };
    case "cancelled":
      return { text: "Stopped", tone: "amber" };
    case "interrupted":
      return { text: "Interrupted: resume it from Importing", tone: "amber" };
    default:
      return { text: "Did not finish", tone: "red" };
  }
}

interface Props {
  pick: string | null;
  onWaiting: () => void;
  onShowPhotos: (filter: Filter, title: string) => void;
  onStarted: (job: JobStatus) => void;
}

export function History({ pick, onWaiting, onShowPhotos, onStarted }: Props) {
  const { notify, fail } = useNotices();
  const [sessions, setSessions] = useState<ImportSession[] | null>(null);
  const [moreSessions, setMoreSessions] = useState("");
  const [chosen, setChosen] = useState<string | null>(pick);
  const [show, setShow] = useState<Show>("all");
  const [text, setText] = useState("");
  const [files, setFiles] = useState<ImportFile[] | null>(null);
  const [moreFiles, setMoreFiles] = useState("");
  const [total, setTotal] = useState<number | null>(null);

  const loadSessions = useCallback(
    async (cursor?: string) => {
      try {
        const page = await call("imports/list_import_sessions", { page_size: 50, cursor: cursor ?? null });
        setSessions((old) => (cursor ? [...(old ?? []), ...page.items] : page.items));
        setMoreSessions(page.next_cursor);
        if (!cursor) setChosen((c) => c ?? page.items[0]?.session_id ?? null);
      } catch (e) {
        setSessions([]);
        fail(e, "Loading Import history");
      }
    },
    [fail],
  );

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  const query = useCallback(
    (cursor: string | null) => {
      const s = SHOWS.find((x) => x.key === show)!;
      return call("imports/list_import_files", {
        session_id: chosen!,
        status: s.status ?? null,
        failed_only: !!s.failed,
        text: text.trim() || null,
        cursor,
        page_size: PAGE,
      });
    },
    [chosen, show, text],
  );

  useEffect(() => {
    if (!chosen) return;
    let live = true;
    const timer = setTimeout(() => {
      query(null)
        .then((page) => {
          if (!live) return;
          setFiles(page.items);
          setMoreFiles(page.next_cursor);
          setTotal(page.total ?? null);
        })
        .catch((e) => {
          if (!live) return;
          setFiles([]);
          fail(e, "Loading the files");
        });
    }, 200);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [chosen, query, fail]);

  const session = sessions?.find((s) => s.session_id === chosen) ?? null;

  const refresh = async () => {
    await loadSessions();
    if (chosen) {
      const page = await query(null);
      setFiles(page.items);
      setMoreFiles(page.next_cursor);
    }
  };

  const retry = async (f: ImportFile) => {
    try {
      const jobId =
        f.status === "Filtered" && !f.problem
          ? await call("copies/start_import_anyway", { session_id: f.session_id, file_ids: [f.file_id] })
          : await call("imports/start_retry_import_files", { session_id: f.session_id, file_ids: [f.file_id], which: "failed" });
      onStarted(await call("jobs/get_job", { job_id: jobId }));
      notify(`${f.file_name}: on its way. Its line here changes when it is done.`, "done");
      setTimeout(() => void refresh().catch(() => undefined), 2500);
    } catch (e) {
      fail(e, f.file_name);
    }
  };

  const keepVersion = async (f: ImportFile) => {
    try {
      notify(`${f.file_name}: ${await keepAsNewVersion(f.file_id)}`, "done");
      await refresh();
    } catch (e) {
      fail(e, f.file_name);
    }
  };

  const saveList = async () => {
    if (!session) return;
    try {
      const all = await callAll<"imports/list_import_files", ImportFile>("imports/list_import_files", { session_id: session.session_id, page_size: 500 }, 200000);
      const rows = [["File", "Came from", "Went to", "Result", "Why", "Photo ID"], ...all.map((f) => [f.file_name, f.original_folder, wentWords(f), resultWords(f), whyWords(f), f.photo_id ?? ""])];
      const csv = rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\r\n");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
      a.download = `Import ${session.source_name} ${session.started.slice(0, 10)}.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
      notify(`The list of ${plural(all.length, "file")} is saved as ${a.download}.`, "done");
    } catch (e) {
      fail(e, "Save the list");
    }
  };

  const showPhotos = () => {
    if (!session) return;
    if (!session.totals.added) {
      notify("No photos from this import are in the archive yet.");
      return;
    }
    onShowPhotos(sessionFilter([session.session_id]), `Import ${whenWords(session.started)}`);
  };

  const showDates = () => {
    if (!session) return;
    onShowPhotos(
      makeFilter([
        { type: "rule", kind: "import_session", session_ids: [session.session_id] },
        { type: "rule", kind: "date_level", levels: [3, 4, 5] },
      ]),
      `Dates to check, import ${whenWords(session.started)}`,
    );
  };

  const t = session?.totals;
  const note = session ? originalsNote([session]) : "not_yet";
  const boxes = t
    ? [
        { n: t.added, title: "Added to the archive", go: showPhotos, goWords: "Show in Photo Review" },
        { n: t.dates_to_check, title: "Dates to check", go: showDates, goWords: "Open Needs review" },
        ...(t.waiting || session?.review_before_archive ? [{ n: t.waiting, title: "Waiting for approval", go: onWaiting, goWords: "Open" }] : []),
        { n: t.already_in_archive, title: "Already in the archive", go: () => setShow("copies"), goWords: "Show them" },
        { n: t.copies_in_import, title: "Copies found", note: "The best copy of each was kept", go: () => setShow("copies"), goWords: "Show them" },
        { n: t.skipped + t.filtered + t.unpaired, title: "Skipped", go: () => setShow(t.filtered ? "filtered" : "skipped"), goWords: "Show why" },
        { n: t.failed, title: "Problems", go: () => setShow("problems"), goWords: `Show the ${t.failed}`, red: true },
      ]
    : [];

  return (
    <div className="iw-history">
      <div className="iw-sessions" role="listbox" aria-label="Past imports">
        <h2 className="iw-title">Import history</h2>
        {sessions === null && <p className="muted">Loading…</p>}
        {sessions?.length === 0 && <p className="muted">No imports yet.</p>}
        {sessions?.map((s) => {
          const st = stateWords(s);
          return (
            <button
              key={s.session_id}
              role="option"
              aria-selected={s.session_id === chosen}
              className={`iw-session${s.session_id === chosen ? " on" : ""}`}
              onClick={() => {
                setChosen(s.session_id);
                setShow("all");
                setText("");
              }}
            >
              <div className="row-split">
                <strong>{whenWords(s.started)}</strong>
                <span className="muted small">{plural(s.totals.found, "file")}</span>
              </div>
              <div className="muted">{s.source_name}</div>
              <div className={`small ${st.tone}`}>{st.text}</div>
            </button>
          );
        })}
        {moreSessions && (
          <button className="btn ghost" onClick={() => void loadSessions(moreSessions)}>
            Show older imports
          </button>
        )}
      </div>
      <div className="iw-main">
        {!session ? (
          <p className="muted">Pick an import on the left.</p>
        ) : (
          <>
            <div className="row-split">
              <div>
                <h2 className="iw-title">{whenWords(session.started)}</h2>
                <div className="muted">
                  {session.source_name}
                  {session.finished ? ` · ${tookWords(session.started, session.finished)}` : ""}
                  {session.finished && rateWords(session.totals.found, session.started, session.finished) ? ` (${rateWords(session.totals.found, session.started, session.finished)})` : ""} · {session.originals === "move" ? "Move" : "Copy"}
                  {session.review_before_archive ? " · Review first" : ""}
                </div>
              </div>
              <div className="row-gap">
                <button className="btn" onClick={showPhotos}>
                  <Image size={14} aria-hidden="true" /> Show these photos
                </button>
                <button className="btn" onClick={() => void saveList()}>
                  <Upload size={14} aria-hidden="true" /> Save the list…
                </button>
              </div>
            </div>
            {session.originals === "move" ? (
              <div className={`iw-callout ${session.state === "finished" ? "green" : "amber"}`}>
                {session.state === "finished" ? <CircleCheck size={16} aria-hidden="true" /> : <TriangleExclamationPoint size={16} aria-hidden="true" />}{" "}
                <span>
                  {session.state === "finished"
                    ? `Move: ${plural(session.originals_deleted, "original")} deleted after their copies were read back and matched. Anything that failed stays where it was.`
                    : "Move: originals are deleted only after the whole import has finished and each copy is checked."}
                </span>
              </div>
            ) : note === "nothing" ? null : note === "safe" ? (
              <div className="iw-callout green">
                <CircleCheck size={16} aria-hidden="true" />{" "}
                <span>
                  <strong>Safe to delete the originals.</strong> Every file from this import has a copy in the archive or in staging.
                </span>
              </div>
            ) : (
              <div className="iw-callout amber">
                <TriangleExclamationPoint size={16} aria-hidden="true" />{" "}
                <span>
                  <strong>Don't delete the originals yet.</strong> Not every file from this import has a checked copy{t?.failed ? `: ${plural(t.failed, "file")} had a problem` : ""}.
                </span>
              </div>
            )}
            <div className="iw-totals six">
              {boxes.map((b) => (
                <div key={b.title} className="iw-total">
                  <div className={`iw-total-n${b.red && b.n ? " red" : ""}`}>{b.n.toLocaleString()}</div>
                  <strong>{b.title}</strong>
                  {b.note && <div className="muted small">{b.note}</div>}
                  {b.n > 0 && (
                    <button className="link small" onClick={b.go}>
                      {b.goWords}
                    </button>
                  )}
                </div>
              ))}
            </div>
            <section className="box open iw-files">
              <div className="box-head">
                <span className="box-toggle">
                  Every file <span className="muted">{total !== null ? plural(total, "file") : ""}</span>
                </span>
                <div className="seg" role="tablist" aria-label="Show">
                  {SHOWS.filter((s) => s.key === "all" || s.key === show || !t || showCount(s.key, t) > 0).map((s) => (
                    <button key={s.key} role="tab" aria-selected={show === s.key} className={show === s.key ? "on" : ""} onClick={() => setShow(s.key)}>
                      {s.label} {t && <span className="iw-count">{showCount(s.key, t).toLocaleString()}</span>}
                    </button>
                  ))}
                </div>
                <label className="iw-find">
                  <Search size={13} aria-hidden="true" />
                  <input className="input" aria-label="Find a file or folder" placeholder="Find a file or folder" value={text} onChange={(e) => setText(e.target.value)} />
                </label>
              </div>
              <table className="table">
                <thead>
                  <tr>
                    <th>File</th>
                    <th>Came from</th>
                    <th>Went to</th>
                    <th>Result</th>
                    <th>Why</th>
                    <th aria-label="Action" />
                  </tr>
                </thead>
                <tbody>
                  {files === null && (
                    <tr>
                      <td colSpan={6} className="muted">
                        Loading…
                      </td>
                    </tr>
                  )}
                  {files?.length === 0 && (
                    <tr>
                      <td colSpan={6} className="muted">
                        No files {show === "all" && !text ? "in this import" : "match"}.
                      </td>
                    </tr>
                  )}
                  {files?.map((f) => {
                    const result = resultWords(f);
                    return (
                      <tr key={f.file_id}>
                        <td className="iw-cut">{f.file_name}</td>
                        <td className="iw-cut muted" title={f.original_folder}>
                          {shortFolder(f.original_folder)}
                        </td>
                        <td className="iw-cut" title={f.went_to ?? undefined}>
                          {wentWords(f)}
                        </td>
                        <td className={f.problem ? "red" : f.status === "Archived" ? "green" : ""}>{result}</td>
                        <td className="iw-cut" title={whyWords(f)}>
                          {whyWords(f)}
                        </td>
                        <td>
                          {f.problem ? (
                            <button className="link" onClick={() => void retry(f)}>
                              Try again
                            </button>
                          ) : f.status === "NotKept" && f.exported === "edited_elsewhere" ? (
                            <button className="link" onClick={() => void keepVersion(f)}>
                              {KEEP_VERSION}
                            </button>
                          ) : f.status === "Filtered" ? (
                            <button className="link" onClick={() => void retry(f)}>
                              Import anyway
                            </button>
                          ) : f.status === "Skipped" ? (
                            <button
                              className="link"
                              onClick={() =>
                                notify(
                                  "This file is not a type the app reads (or it is a video and Skip videos was ticked). Add its ending in Settings › Import, or untick Skip videos, and import again.",
                                )
                              }
                            >
                              Import anyway
                            </button>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {moreFiles && (
                <button
                  className="btn ghost"
                  onClick={() =>
                    void query(moreFiles)
                      .then((page) => {
                        setFiles((old) => [...(old ?? []), ...page.items]);
                        setMoreFiles(page.next_cursor);
                      })
                      .catch((e) => fail(e, "Loading more files"))
                  }
                >
                  Show more files
                </button>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  );
}
