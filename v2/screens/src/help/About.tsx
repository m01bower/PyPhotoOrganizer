/**
 * Help › About PyPhotoOrganizer (CC-102, owner's request 26 Dec 2026): at the top of Help. The version and build
 * date, where the library's database and its folders are, the licence line and the map credit. "Copy details"
 * copies a plain-text block for reporting a problem: the version, the system and the places, never anything
 * about the photos (storage.get_about).
 */
import { Copy } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { call } from "../api/client";
import type { AboutDisk, AboutInfo } from "../api/types";
import { useNotices } from "../state/notices";

export const ABOUT_ID = "about";
export const ABOUT_TITLE = "About PyPhotoOrganizer";
export const MAP_CREDIT = "© OpenStreetMap contributors · Protomaps";
export const LICENCE_WORDS =
  "Licence: not chosen yet; it waits for the original author's written OK. The free parts it is built with (Python, React, Electron, SQLite, ExifTool and others) keep their own licences.";

const KIND_WORDS: Record<string, string> = {
  archive: "Archive disk",
  video: "Video disk",
  prior_revision: "Prior revisions",
  delete_vault: "Delete vault",
  backup: "Backup folder",
};

function diskLine(d: AboutDisk): string {
  const where = d.location ?? "this computer does not know where it is yet";
  return `${KIND_WORDS[d.kind] ?? d.kind} “${d.name}”: ${where}${d.location && !d.there ? " (cannot be opened now)" : ""}`;
}

/** The plain-text block Copy details puts on the clipboard. */
export function aboutText(a: AboutInfo): string {
  return [
    `PyPhotoOrganizer ${a.version}`,
    `Built: ${a.build_date ?? "from source"}`,
    `System: ${a.system}`,
    `Library database: ${a.database}`,
    ...a.disks.map(diskLine),
    `Settings folder: ${a.settings_folder}`,
    ...(a.log_folder ? [`Log folder: ${a.log_folder}`] : []),
  ].join("\n");
}

export function About() {
  const { notify, fail } = useNotices();
  const [about, setAbout] = useState<AboutInfo | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    call("storage/get_about", {})
      .then((a) => live && setAbout(a))
      .catch(() => live && setProblem("The details could not be read just now. Close Help and open it again."));
    return () => {
      live = false;
    };
  }, []);

  const copy = async () => {
    if (!about) return notify("The details are still loading: try again in a moment.", "info");
    try {
      await navigator.clipboard.writeText(aboutText(about));
      notify("Copied the details. Paste them into your message about the problem.", "done");
    } catch (e) {
      fail(e, "Copy details");
    }
  };

  return (
    <article className="hp-article hp-about" aria-label={ABOUT_TITLE}>
      <h1>{ABOUT_TITLE}</h1>
      {problem && <p className="muted">{problem}</p>}
      {!about && !problem && <p className="muted">Loading…</p>}
      {about && (
        <dl className="hp-about-list">
          <dt>Version</dt>
          <dd>{about.version}</dd>
          <dt>Built</dt>
          <dd>{about.build_date ?? "from source (not an installed copy)"}</dd>
          <dt>Library database</dt>
          <dd className="hp-path">{about.database}</dd>
          {about.disks.map((d, i) => (
            <Fragment key={i}>
              <dt>
                {KIND_WORDS[d.kind] ?? d.kind} “{d.name}”
              </dt>
              <dd className="hp-path">
                {d.location ?? "This computer does not know where it is yet."}
                {d.location && !d.there && <span className="muted"> (cannot be opened now)</span>}
              </dd>
            </Fragment>
          ))}
          <dt>Settings folder</dt>
          <dd className="hp-path">{about.settings_folder}</dd>
          {about.log_folder && (
            <>
              <dt>Log folder</dt>
              <dd className="hp-path">{about.log_folder}</dd>
            </>
          )}
          <dt>System</dt>
          <dd>{about.system}</dd>
        </dl>
      )}
      <p className="muted small">{LICENCE_WORDS}</p>
      <p className="muted small">Map: {MAP_CREDIT}</p>
      <button className="btn primary" onClick={() => void copy()}>
        <Copy size={14} aria-hidden /> Copy details
      </button>
      <p className="muted small">Copy details copies the version and where things are kept, to paste into a message when you report a problem. Nothing about your photos is copied.</p>
    </article>
  );
}
