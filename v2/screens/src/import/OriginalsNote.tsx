/**
 * What may be done with the originals of an import (Running and Import history): the green "Safe to delete the
 * originals", what to keep first, "Don't delete the originals yet", or for Move exactly what was and was not
 * removed. Green only when no file of the import's folders is left without a copy (CC-091).
 */
import { CircleCheck, TriangleExclamationPoint } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { ImportSession, LeftOutFile, LeftOutWhy } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { keepList, leftOutCount, moveWords, notYetWords, originalsNote, SAFE_WORDS } from "./result";

export const LEFT_OUT_WORDS: Record<LeftOutWhy, string> = {
  filtered: "Left out: too small, or one of the kinds under What to skip",
  not_photo: "Not a photo or video the app reads",
  video: "A video, and videos were skipped",
  notes: "A notes file that belongs to no photo there",
  big_notes: "A large notes file; only its details were kept",
  edited_copy: "The iPhone's edited copy. The edits were read from it; the picture itself was not copied",
  folder: "A folder that was not looked into",
};

const PAGE = 200;

/** Every file without a copy, of all sources of the import. */
function LeftOutList({ sessions, onClose }: { sessions: ImportSession[]; onClose: () => void }) {
  const { fail } = useNotices();
  const [files, setFiles] = useState<LeftOutFile[] | null>(null);
  const key = sessions.map((s) => s.session_id).join(" ");
  useEffect(() => {
    let live = true;
    (async () => {
      const all: LeftOutFile[] = [];
      for (const session_id of key.split(" ")) {
        let cursor: string | null = null;
        do {
          const p: { items: LeftOutFile[]; next_cursor: string } = await call("imports/list_left_out_files", { session_id, cursor, page_size: PAGE });
          all.push(...p.items);
          if (live) setFiles([...all]);
          cursor = p.next_cursor || null;
        } while (cursor && live);
      }
    })().catch((e) => live && fail(e, "Listing the files"));
    return () => {
      live = false;
    };
  }, [key, fail]);
  return (
    <Modal title="Files that have no copy" onClose={onClose} className="iw-left-out" foot={<><span className="spacer" /><button className="btn primary" onClick={onClose}>Close</button></>}>
      <p>Keep these files before you delete the folder. They are not in the archive.</p>
      {!files && <p className="muted">Reading the list…</p>}
      <table className="table">
        <tbody>
          {files?.map((f, i) => (
            <tr key={i}>
              <td>
                <strong>{f.file_name}</strong>
                <div className="muted small">{f.original_folder}</div>
              </td>
              <td>{LEFT_OUT_WORDS[f.why]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Modal>
  );
}

export function OriginalsNote({ sessions }: { sessions: ImportSession[] }) {
  const [all, setAll] = useState(false);
  const note = originalsNote(sessions);
  if (note === "nothing") return null;
  const left = leftOutCount(sessions);
  const keep = (
    <>
      {keepList(sessions)}{" "}
      <button className="link" onClick={() => setAll(true)}>
        {left === 1 ? "See why" : `See all ${left.toLocaleString()}`}
      </button>
    </>
  );
  const green = note === "safe" || note === "moved";
  return (
    <div className={`iw-callout ${green ? "green" : "amber"}`}>
      {green ? <CircleCheck size={16} aria-hidden="true" /> : <TriangleExclamationPoint size={16} aria-hidden="true" />}{" "}
      <span>
        {note === "safe" && <><strong>Safe to delete the originals.</strong> {SAFE_WORDS}</>}
        {note === "keep" && (
          <>
            <strong>All your photos are copied.</strong> Before you delete this folder, keep {left === 1 ? "this file, it has" : "these files, they have"} no copy: {keep}
          </>
        )}
        {note === "not_yet" && <><strong>Don't delete the originals yet.</strong> {notYetWords(sessions)}</>}
        {(note === "moved" || note === "move") && (
          <>
            <strong>Move:</strong> {moveWords(sessions)}
            {left > 0 && sessions.every((s) => s.finished) && <> Before you delete this folder, keep {left === 1 ? "this file, it has" : "these files, they have"} no copy: {keep}</>}
          </>
        )}
      </span>
      {all && <LeftOutList sessions={sessions.filter((s) => s.left_out.count)} onClose={() => setAll(false)} />}
    </div>
  );
}

/** What carrying on or stopping means for the originals, in the questions about them: exact for a Move (CC-091). */
export function originalsStay(sessions: ImportSession[]): string {
  if (!sessions.some((s) => s.originals === "move")) return "Nothing is deleted from your originals.";
  const words = moveWords(sessions);
  return words[0].toUpperCase() + words.slice(1);
}
