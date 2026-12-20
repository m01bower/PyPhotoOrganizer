/**
 * Group into sub-albums (board AlbumGrouped): a filter album's photos split into generated
 * sub-albums by up to 3 levels, such as Place then Day. Each level is a chip with ×; "+ Add a level"
 * opens the levels by section. Changes go into the draft like every other setting.
 */
import { useFeatures } from "../settings/holidaysFeature";
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { GROUP_LEVEL_WORDS, groupSectionsFor } from "../api/filters";
import type { GroupLevel } from "../api/types";

export const MAX_LEVELS = 3;

export function GroupLevels({ levels, onChange, onFull }: {
  levels: string[];
  onChange: (levels: string[]) => void;
  /** Said when a fourth level is asked for. */
  onFull: () => void;
}) {
  const [open, setOpen] = useState(false);
  const words = (l: string) => GROUP_LEVEL_WORDS[l as GroupLevel] ?? l;
  const on = useFeatures();
  return (
    <div className="al-section" aria-label="Group into sub-albums">
      <div className="al-head">
        <strong>Group into sub-albums</strong>
        <span className="muted">up to {MAX_LEVELS} levels</span>
      </div>
      <div className="al-levels">
        {!levels.length && <span className="muted">Not grouped</span>}
        {levels.map((l, i) => (
          <span key={l} className="al-level">
            <span className="muted">Level {i + 1}</span> {words(l)}
            <button className="al-level-x" aria-label={`Remove level ${i + 1} ${words(l)}`} onClick={() => onChange(levels.filter((x) => x !== l))}>
              <X size={16} aria-hidden="true" />
            </button>
          </span>
        ))}
        <button className="link al-add" aria-expanded={open} onClick={() => (levels.length >= MAX_LEVELS ? onFull() : setOpen(!open))}>
          <Plus size={13} /> Add a level
        </button>
      </div>
      {open && (
        <div className="al-level-menu" role="menu" aria-label="Levels">
          {groupSectionsFor(on).map((s) => (
            <div key={s.title} className="al-level-group">
              <span className="al-label">{s.title}</span>
              {s.levels
                .filter((l) => !levels.includes(l))
                .map((l) => (
                  <button
                    key={l}
                    role="menuitem"
                    className="al-chip"
                    onClick={() => {
                      setOpen(false);
                      onChange([...levels, l]);
                    }}
                  >
                    {words(l)}
                  </button>
                ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
