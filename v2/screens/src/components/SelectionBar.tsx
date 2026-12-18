/**
 * The selection bar (Spec 7, Details panel; boards PhotoReviewMany and UnderwaterStart): shown when
 * two or more photos are selected. With stars or a colour waiting it offers Cancel and Apply to N
 * photos; otherwise the selection's actions: Favourite, Red X, Edit, Compare, Underwater fix (the
 * edit screens' button), Correct date, Add to album, Delete marked, More (the right-click menu) and
 * Deselect.
 */
import { Calendar, ChevronDown, Columns2, Heart, Pencil, SquarePlus, Trash2, X } from "lucide-react";
import { useState, type MouseEvent, type ReactNode } from "react";
import { call } from "../api/client";
import { plainDate } from "../api/filters";
import type { ColourLabel } from "../api/types";
import { useNotices } from "../state/notices";
import { enteredAnswer } from "./IssuesBox";
import { DatePicker } from "./DatePicker";
import { Popover } from "./Popover";

interface Props {
  ids: number[];
  staged: { rating?: number; colour?: ColourLabel | null };
  /** Buttons other screens add (the edit screens' Underwater fix). */
  extra?: ReactNode;
  onFavourite: () => void;
  onRedX: () => void;
  onAddToAlbum: () => void;
  /** Edit (E), Compare side by side (C) and Delete marked photos… (Del). */
  onEdit?: () => void;
  onCompare?: () => void;
  onDeleteMarked?: () => void;
  onMore: (x: number, y: number) => void;
  onDeselect: () => void;
  onCancelStaged: () => void;
  onApply: () => void;
  /** The photos' dates changed in the engine. */
  onChanged: (ids: number[]) => void;
}

type Unit = "day" | "month" | "year";

export function SelectionBar({ ids, staged, extra, onFavourite, onRedX, onAddToAlbum, onEdit, onCompare, onDeleteMarked, onMore, onDeselect, onCancelStaged, onApply, onChanged }: Props) {
  const { notify, fail } = useNotices();
  const [dating, setDating] = useState(false);
  const [unit, setUnit] = useState<Unit>("day");
  const [value, setValue] = useState("");
  const waiting = staged.rating !== undefined || staged.colour !== undefined;
  const n = ids.length;

  const useDate = async () => {
    const answer = enteredAnswer(unit, value);
    if (!answer) {
      notify("Enter the day, the month or the year first.", "info");
      return;
    }
    try {
      const r = await call("review/set_taken_date", { photo_ids: ids, date: answer });
      setDating(false);
      setValue("");
      onChanged(ids);
      notify(`Date set to ${plainDate(answer.value)} for ${r.changed} photo${r.changed === 1 ? "" : "s"}`, "done", {
        label: "Undo",
        run: () => void call("review/undo_last_decision", {}).then(() => onChanged(ids)),
      });
    } catch (e) {
      fail(e, "Correct date");
    }
  };

  return (
    <div className="selection-bar" role="region" aria-label="Selection">
      <strong className="accent">{n} selected</strong>
      {waiting ? (
        <>
          {staged.rating !== undefined && (
            <span>
              Change to <strong>{staged.rating ? `${staged.rating} stars` : "no stars"}</strong>
            </span>
          )}
          {staged.colour !== undefined && (
            <span>
              Colour label <strong>{staged.colour ?? "none"}</strong>
            </span>
          )}
          <span className="spacer" />
          <button className="btn ghost" onClick={onCancelStaged}>
            Cancel
          </button>
          <button className="btn primary" onClick={onApply}>
            Apply to {n} photos
          </button>
        </>
      ) : (
        <>
          <button className="btn ghost" onClick={onFavourite}>
            <Heart size={14} aria-hidden="true" /> Favourite <span className="kbd">F</span>
          </button>
          <button className="btn ghost" onClick={onRedX}>
            <X size={14} aria-hidden="true" /> Red X <span className="kbd">D</span>
          </button>
          {onEdit && (
            <button className="btn ghost" onClick={onEdit}>
              <Pencil size={14} aria-hidden="true" /> Edit <span className="kbd">E</span>
            </button>
          )}
          {onCompare && (
            <button className="btn ghost" onClick={onCompare}>
              <Columns2 size={14} aria-hidden="true" /> Compare <span className="kbd">C</span>
            </button>
          )}
          {extra}
          <span className="shortcut-wrap">
            <button className="btn ghost" aria-expanded={dating} onClick={() => setDating((d) => !d)}>
              <Calendar size={14} aria-hidden="true" /> Correct date
            </button>
            {dating && (
              <Popover onClose={() => setDating(false)} className="up correct-many" label="Correct date">
                <div className="muted small">The date for all {n} photos</div>
                <DatePicker precision={unit} value={value} onChange={(v, p) => { setValue(v); setUnit(p); }} onSubmit={() => void useDate()} onCancel={() => setDating(false)} />
                <button className="btn primary wide" onClick={() => void useDate()}>
                  {enteredAnswer(unit, value) ? `Use ${plainDate(value)} for ${n} photos` : `Use this date for ${n} photos`}
                </button>
              </Popover>
            )}
          </span>
          <button className="btn ghost" onClick={onAddToAlbum}>
            <SquarePlus size={14} aria-hidden="true" /> Add to album
          </button>
          {onDeleteMarked && (
            <button className="btn ghost" onClick={onDeleteMarked}>
              <Trash2 size={14} aria-hidden="true" /> Delete marked…
            </button>
          )}
          <button
            className="btn ghost"
            onClick={(e: MouseEvent) => {
              const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
              onMore(r.left, r.top - 8);
            }}
          >
            More <ChevronDown size={13} aria-hidden="true" />
          </button>
          <span className="spacer" />
          <button className="btn ghost" onClick={onDeselect}>
            Deselect <span className="kbd">Esc</span>
          </button>
        </>
      )}
    </div>
  );
}
