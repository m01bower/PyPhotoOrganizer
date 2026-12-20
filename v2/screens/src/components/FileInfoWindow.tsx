/**
 * All file information (Ctrl+I, right-click › All file information…, and the link in the details panel; CC-072):
 * every field in the photo's or video's file, not just its dates: camera (EXIF), IPTC, XMP, GPS, maker notes,
 * a video's QuickTime fields, and each sidecar as read at import. Read from the file as it is now
 * (images.get_file_info; read only). When its disk is not connected, what was read at import, and it says so.
 * One photo at a time; with several chosen, the arrows (and ← →) step through them. A box finds rows by name
 * or value; Copy all copies the whole list as plain text.
 */
import { windowOver } from "../state/keyScope";
import { ChevronLeft, ChevronRight, Copy, FileText, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import type { FileInfo } from "../api/types";
import { useNotices } from "../state/notices";
import { Modal } from "./Dialogs";

/** The list as plain text: each heading, then "Field: value" lines. */
export function fileInfoText(info: FileInfo): string {
  const out = [info.file_name, ...(info.note ? [info.note] : []), ""];
  for (const g of info.groups) {
    out.push(g.heading);
    for (const r of g.rows) out.push(`  ${r.name}: ${r.value}`);
    out.push("");
  }
  return out.join("\n").trimEnd() + "\n";
}

export function FileInfoWindow({ ids, onClose }: { ids: number[]; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [at, setAt] = useState(0);
  const [info, setInfo] = useState<FileInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const id = ids[Math.min(at, ids.length - 1)];

  useEffect(() => {
    let live = true;
    setInfo(null);
    setError(null);
    call("images/get_file_info", { photo_id: id })
      .then((i) => live && setInfo(i))
      .catch((e) => live && setError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [id]);

  // ← and → step through the chosen photos (not while typing in the find box).
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if ((t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) || windowOver(".file-info")) return;
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        e.stopPropagation();
        setAt((a) => Math.max(0, Math.min(ids.length - 1, a + (e.key === "ArrowRight" ? 1 : -1))));
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [ids.length]);

  const shown = useMemo(() => {
    if (!info) return [];
    const words = text.trim().toLocaleLowerCase();
    if (!words) return info.groups;
    return info.groups
      .map((g) => ({ ...g, rows: g.rows.filter((r) => r.name.toLocaleLowerCase().includes(words) || r.value.toLocaleLowerCase().includes(words)) }))
      .filter((g) => g.rows.length);
  }, [info, text]);
  const count = info ? info.groups.reduce((n, g) => n + g.rows.length, 0) : 0;

  const copyAll = async () => {
    if (!info) return notify("The information is still loading: try again in a moment.", "info");
    try {
      await navigator.clipboard.writeText(fileInfoText(info));
      notify(`Copied all ${count.toLocaleString()} fields of ${info.file_name}.`, "done");
    } catch (e) {
      fail(e, "Copy all");
    }
  };

  return (
    <Modal
      title="All file information"
      onClose={onClose}
      back
      className="file-info"
      foot={
        <>
          <span className="muted small">Read only: nothing in the file is changed.</span>
          <span className="spacer" />
          <button className="btn" onClick={() => void copyAll()}>
            <Copy size={15} aria-hidden="true" /> Copy all
          </button>
          <button className="btn primary" onClick={onClose}>
            Close
          </button>
        </>
      }
    >
      <div className="fi-head">
        <FileText size={20} aria-hidden="true" />
        <strong className="fi-name">{info?.file_name ?? "Loading…"}</strong>
        {ids.length > 1 && (
          <span className="fi-steps">
            <button className="btn" aria-label="Previous photo" title="Previous photo (←)" onClick={() => setAt((a) => Math.max(0, a - 1))}>
              <ChevronLeft size={18} aria-hidden="true" />
            </button>
            <span>
              {at + 1} of {ids.length}
            </span>
            <button className="btn" aria-label="Next photo" title="Next photo (→)" onClick={() => setAt((a) => Math.min(ids.length - 1, a + 1))}>
              <ChevronRight size={18} aria-hidden="true" />
            </button>
          </span>
        )}
        <span className="spacer" />
        <label className="fi-find">
          <Search size={15} aria-hidden="true" />
          <input
            className="input"
            aria-label="Find a field"
            placeholder="Find a field or value"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Escape") onClose();
            }}
          />
        </label>
      </div>
      {info?.note && <div className="fi-note" role="note">{info.note}</div>}
      {error && <p className="fi-note">The information could not be read: {error}</p>}
      {!info && !error && <p className="muted">Reading the file…</p>}
      {info && !shown.length && <p className="muted">{text.trim() ? "No field or value has those words." : "This file holds no information."}</p>}
      <div className="fi-groups">
        {shown.map((g) => (
          <section key={g.heading} className="fi-group" aria-label={g.heading}>
            <h3>
              {g.heading} <span className="muted small">{g.rows.length}</span>
            </h3>
            <table className="fi-rows">
              <tbody>
                {g.rows.map((r, i) => (
                  <tr key={`${r.name}:${i}`}>
                    <th scope="row">{r.name}</th>
                    <td>{r.value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ))}
      </div>
    </Modal>
  );
}
