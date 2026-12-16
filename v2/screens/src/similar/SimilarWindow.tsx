/**
 * Similar photos (Spec 3, Culling; Spec 7, Needs review › Similar photos): the stacks down the
 * left, oldest first, with the chosen stack's photos on the right, each with its closeness to the
 * suggested pick. Compare opens the stack side by side. "Look-alikes" searches from one photo,
 * within the time window or across the whole library whatever the dates (a WhatsApp copy, a print
 * scan, a copy with a wrong date). Stacks are settled one at a time, never in bulk.
 */
import { useCallback, useEffect, useState } from "react";
import { call, photoImage } from "../api/client";
import { plainDate } from "../api/filters";
import type { GroupStatus, SimilarGroup, SimilarGroupDetail, SimilarPhoto } from "../api/types";
import { useNotices } from "../state/notices";
import { closenessWords } from "./words";
import "./similar.css";
import { BackToPhotos } from "../components/BackToPhotos";

const STATUS_WORDS: Record<GroupStatus, string> = { open: "To look at", kept_all: "Kept all", settled: "Settled" };

interface Props {
  /** The photo to search from (the grid's focused photo), if any. */
  photoId: number | null;
  start?: "stacks" | "lookalikes";
  onCompare: (groupId: number) => void;
  onOpenLarge: (ids: number[], start: number) => void;
  onClose: () => void;
  /** Bumped by Photo Review after a stack is decided, to reload the list. */
  refreshToken?: number;
}

export function SimilarWindow({ photoId, start = "stacks", onCompare, onOpenLarge, onClose, refreshToken = 0 }: Props) {
  const [tab, setTab] = useState(start);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (document.querySelector(".large-view")) return;
      const t = e.target as HTMLElement | null;
      if (!(t && (t.tagName === "INPUT" || t.tagName === "SELECT"))) e.stopPropagation(); // not the grid's keys
      if (e.key === "Escape" && !document.querySelector(".compare-view")) onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);
  return (
    <div className="modal-back similar-back" role="dialog" aria-label="Similar photos">
      <div className="modal similar-window">
        <div className="modal-head">
          <BackToPhotos onBack={onClose} escHint />
          <strong>Similar photos</strong>
          <div className="seg">
            <button className={tab === "stacks" ? "on" : ""} onClick={() => setTab("stacks")}>
              Stacks
            </button>
            <button className={tab === "lookalikes" ? "on" : ""} onClick={() => setTab("lookalikes")}>
              Look-alikes
            </button>
          </div>
          <span className="spacer" />
          <button className="btn ghost" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        <div className="modal-body similar-body">
          {tab === "stacks" ? (
            <Stacks onCompare={onCompare} onOpenLarge={onOpenLarge} refreshToken={refreshToken} />
          ) : (
            <LookAlikes photoId={photoId} onOpenLarge={onOpenLarge} />
          )}
        </div>
      </div>
    </div>
  );
}

function Stacks({ onCompare, onOpenLarge, refreshToken }: { onCompare: (id: number) => void; onOpenLarge: Props["onOpenLarge"]; refreshToken: number }) {
  const { fail } = useNotices();
  const [status, setStatus] = useState<GroupStatus>("open");
  const [groups, setGroups] = useState<SimilarGroup[] | null>(null);
  const [cursor, setCursor] = useState("");
  const [total, setTotal] = useState<number | null>(null);
  const [chosen, setChosen] = useState<SimilarGroupDetail | null>(null);

  const load = useCallback(
    async (more: string | null) => {
      try {
        const page = await call("similar/list_similar_groups", { status, cursor: more, page_size: 100 });
        setGroups((g) => (more ? [...(g ?? []), ...page.items] : page.items));
        setCursor(page.next_cursor);
        setTotal(page.total ?? null);
      } catch (e) {
        setGroups([]);
        fail(e, "Listing the stacks");
      }
    },
    [status, fail],
  );

  useEffect(() => {
    setGroups(null);
    setChosen(null);
    void load(null);
  }, [load, refreshToken]);

  const choose = async (id: number) => {
    try {
      setChosen(await call("similar/get_similar_group", { group_id: id }));
    } catch (e) {
      fail(e, "Opening the stack");
    }
  };

  return (
    <div className="similar-split">
      <div className="similar-list">
        <div className="seg">
          {(Object.keys(STATUS_WORDS) as GroupStatus[]).map((s) => (
            <button key={s} className={status === s ? "on" : ""} onClick={() => setStatus(s)}>
              {STATUS_WORDS[s]}
            </button>
          ))}
        </div>
        {groups === null ? (
          <p className="muted">Loading…</p>
        ) : groups.length === 0 ? (
          <p className="muted">
            {status === "open"
              ? "No stacks to look at. Find similar photos (Utilities, Archive maintenance) groups bursts and near-copies."
              : "None yet."}
          </p>
        ) : (
          <ul className="stack-rows">
            {groups.map((g) => (
              <li key={g.group_id}>
                <button className={`stack-row${chosen?.group_id === g.group_id ? " on" : ""}`} onClick={() => void choose(g.group_id)} onDoubleClick={() => onCompare(g.group_id)}>
                  <strong>{g.count} photos</strong>
                  <span className="muted">{g.first_taken ? plainDate(g.first_taken) : "No date"}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {cursor && (
          <button className="btn wide" onClick={() => void load(cursor)}>
            Show more{total !== null && groups ? ` (${total - groups.length} left)` : ""}
          </button>
        )}
      </div>
      <div className="similar-detail">
        {!chosen ? (
          <p className="muted">Choose a stack to see its photos. Double-click or Compare opens them side by side.</p>
        ) : (
          <>
            <div className="row-split">
              <span>
                <strong>{chosen.count} photos</strong> <span className="muted">{STATUS_WORDS[chosen.status]}</span>
              </span>
              <button className="btn primary" onClick={() => onCompare(chosen.group_id)}>
                Compare side by side
              </button>
            </div>
            <div className="similar-strip">
              {chosen.members.map((m, i) => (
                <figure key={m.photo.photo_id} className={`similar-thumb${m.photo.photo_id === chosen.pick_photo_id ? " pick" : ""}`}>
                  <button className="thumb-btn" onClick={() => onOpenLarge(chosen.members.map((x) => x.photo.photo_id), m.photo.photo_id)}>
                    <img src={photoImage(m.photo, "small")} alt={m.photo.file_name} />
                  </button>
                  <figcaption>
                    <strong>{String.fromCharCode(65 + i)}</strong> {m.photo.photo_id === chosen.pick_photo_id ? "Sharpest · " : ""}
                    <span className="muted">{m.photo.photo_id === chosen.pick_photo_id ? "" : closenessWords(m.closeness_bits)}</span>
                    {m.decision && <span className="muted"> · {m.decision === "reject" ? "Trash" : m.decision.replace("_", " ")}</span>}
                  </figcaption>
                </figure>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function LookAlikes({ photoId, onOpenLarge }: { photoId: number | null; onOpenLarge: Props["onOpenLarge"] }) {
  const { fail } = useNotices();
  const [scope, setScope] = useState<"time_window" | "whole_library">("whole_library");
  const [found, setFound] = useState<SimilarPhoto[] | null>(null);
  const [cursor, setCursor] = useState("");

  const load = useCallback(
    async (more: string | null) => {
      if (photoId === null) return;
      try {
        const page = await call("similar/find_similar", { photo_id: photoId, scope, cursor: more, page_size: 100 });
        setFound((f) => (more ? [...(f ?? []), ...page.items] : page.items));
        setCursor(page.next_cursor);
      } catch (e) {
        setFound([]);
        fail(e, "Finding look-alikes");
      }
    },
    [photoId, scope, fail],
  );

  useEffect(() => {
    setFound(null);
    void load(null);
  }, [load]);

  if (photoId === null) return <p className="muted">Select a photo in the grid first; this finds the photos that look like it.</p>;
  return (
    <div className="col">
      <div className="row-gap">
        <span className="muted">Look in</span>
        <div className="seg">
          <button className={scope === "time_window" ? "on" : ""} onClick={() => setScope("time_window")}>
            Shots taken around the same time
          </button>
          <button className={scope === "whole_library" ? "on" : ""} onClick={() => setScope("whole_library")}>
            The whole library, any date
          </button>
        </div>
      </div>
      {found === null ? (
        <p className="muted">Searching…</p>
      ) : found.length === 0 ? (
        <p className="muted">Nothing looks like this photo{scope === "time_window" ? " among the shots taken around it" : ""}. A photo whose look-alike fingerprint is not made yet finds nothing until Find similar photos has run.</p>
      ) : (
        <div className="similar-strip wrap">
          {found.map((s) => (
            <figure key={s.photo.photo_id} className="similar-thumb">
              <button className="thumb-btn" onClick={() => onOpenLarge(found.map((x) => x.photo.photo_id), s.photo.photo_id)}>
                <img src={photoImage(s.photo, "small")} alt={s.photo.file_name} />
              </button>
              <figcaption>
                {s.photo.taken ? plainDate(s.photo.taken.value) : "No date"} <span className="muted">· {closenessWords(s.closeness_bits)}</span>
              </figcaption>
            </figure>
          ))}
        </div>
      )}
      {cursor && (
        <button className="btn" onClick={() => void load(cursor)}>
          Show more
        </button>
      )}
    </div>
  );
}
