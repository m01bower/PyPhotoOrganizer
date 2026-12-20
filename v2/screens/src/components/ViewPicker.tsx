/**
 * The view choices above the grid (Spec 7, Grid; board PhotoReviewGroups; D-41: View choices are
 * buttons above the grid): one button, "View  By day, oldest first", opens a panel with Group by and
 * Then by (two levels at most) in the filter window's sections (When, Where, What, Marks, Date
 * quality), Order, Sub-albums, When opened (groups expanded or collapsed, CC-071), Marks on photos and
 * Titles under photos (CC-071), and the tool bar under the photos (Show tools, CC-081).
 */
import { useFeatures } from "../settings/holidaysFeature";
import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { GROUP_LEVEL_WORDS, groupSectionsFor } from "../api/filters";
import type { Filter, FilterRule, GroupLevel } from "../api/types";
import { Popover } from "./Popover";
import { useShowTitles } from "./PhotoCell";
import { saveShowTitles, saveShowToolBar } from "../settings/appearance";
import { useShowToolBar } from "./ToolBar";
import type { GroupsOpen } from "../state/useGroupFolds";

export interface ViewChoices {
  groupBy: GroupLevel[];
  newestFirst: boolean;
  /** null when the view is not an album (Sub-albums then has nothing to change). */
  subAlbums: boolean | null;
  showMarks: boolean;
}

interface Props extends ViewChoices {
  open: boolean;
  onOpen: (open: boolean) => void;
  onGroupBy: (g: GroupLevel[]) => void;
  onNewestFirst: (n: boolean) => void;
  onSubAlbums: (on: boolean) => void;
  onShowMarks: (on: boolean) => void;
  /** Groups when this view is opened: all open (the standard) or all closed (CC-071). */
  groupsOpen: GroupsOpen;
  onGroupsOpen: (g: GroupsOpen) => void;
  /** A plain-words message (a choice that cannot apply here). */
  onSay: (text: string) => void;
}

const words = (g: GroupLevel | undefined) => (g ? (GROUP_LEVEL_WORDS[g] ?? g) : "None");

/** "By location, then day, oldest first" */
export function viewWords(groupBy: GroupLevel[], newestFirst: boolean): string {
  const by = groupBy.length ? `By ${groupBy.map((g) => words(g).toLowerCase()).join(", then ")}` : "No groups";
  return `${by}, ${newestFirst ? "newest" : "oldest"} first`;
}

function Seg<T extends string | boolean>({ label, value, options, onPick }: { label: string; value: T; options: [T, string][]; onPick: (v: T) => void }) {
  return (
    <div className="view-row">
      <span className="view-row-label">{label}</span>
      <div className="seg" role="group" aria-label={label}>
        {options.map(([v, text]) => (
          <button key={String(v)} className={value === v ? "on" : ""} aria-pressed={value === v} onClick={() => onPick(v)}>
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

export function ViewPicker(p: Props) {
  const on = useFeatures();
  const [level, setLevel] = useState<0 | 1>(0);
  const showTitles = useShowTitles();
  const showTools = useShowToolBar();
  const current = p.groupBy[level];

  const choose = (lv: GroupLevel | null) => {
    if (level === 0) {
      if (lv === null) p.onGroupBy([]);
      else p.onGroupBy(p.groupBy[1] && p.groupBy[1] !== lv ? [lv, p.groupBy[1]] : [lv]);
      return;
    }
    if (lv === null) {
      p.onGroupBy(p.groupBy.slice(0, 1));
      return;
    }
    if (!p.groupBy[0]) {
      p.onSay("Choose Group by first; Then by adds a second level under it.");
      setLevel(0);
      return;
    }
    if (lv === p.groupBy[0]) p.onGroupBy(p.groupBy.slice(0, 1));
    else p.onGroupBy([p.groupBy[0], lv]);
  };

  return (
    <div className="shortcut-wrap">
      <button className="btn ghost view-btn" aria-expanded={p.open} onClick={() => p.onOpen(!p.open)}>
        <span className="muted">View</span> <strong>{viewWords(p.groupBy, p.newestFirst)}</strong> <ChevronDown size={13} aria-hidden="true" />
      </button>
      {p.open && (
        <Popover onClose={() => p.onOpen(false)} className="right group-picker" label="View">
          <div className="view-head">
            <div className="seg level-tabs" role="tablist" aria-label="Level">
              <button role="tab" aria-selected={level === 0} className={level === 0 ? "on" : ""} onClick={() => setLevel(0)}>
                Group by <strong>{words(p.groupBy[0])}</strong>
              </button>
              <button role="tab" aria-selected={level === 1} className={level === 1 ? "on" : ""} onClick={() => setLevel(1)}>
                Then by <strong>{words(p.groupBy[1])}</strong>
              </button>
            </div>
            <span className="spacer" />
            <button className="btn primary" onClick={() => p.onOpen(false)}>
              Done
            </button>
          </div>
          <div className="group-cols">
            {groupSectionsFor(on).map((sec) => (
              <ul key={sec.title} className="group-col" aria-label={sec.title}>
                <li className="menu-heading">{sec.title}</li>
                {sec.levels.map((lv) => (
                  <li key={lv}>
                    <button className={`menu-item${current === lv ? " chosen" : ""}`} role="menuitemradio" aria-checked={current === lv} onClick={() => choose(lv)}>
                      {words(lv)}
                    </button>
                  </li>
                ))}
              </ul>
            ))}
          </div>
          <div className="view-rows">
            <div className="view-row">
              <span className="view-row-label">{level === 0 ? "Groups" : "Second level"}</span>
              <button className="btn" onClick={() => choose(null)}>
                {level === 0 ? "No groups" : "No second level"}
              </button>
            </div>
            <Seg label="Order" value={p.newestFirst} options={[[false, "Oldest first"], [true, "Newest first"]]} onPick={p.onNewestFirst} />
            <Seg
              label="Sub-albums"
              value={p.subAlbums ?? true}
              options={[[true, "Included"], [false, "Not included"]]}
              onPick={(v) => (p.subAlbums === null ? p.onSay("Sub-albums apply when an album is shown: pick one in the sidebar first.") : p.onSubAlbums(v))}
            />
            <Seg
              label="When opened"
              value={p.groupsOpen}
              options={[["expanded", "Groups expanded"], ["collapsed", "Groups collapsed"]]}
              onPick={(v) => {
                p.onGroupsOpen(v);
                if (!p.groupBy.length) p.onSay("This applies once the photos are in groups: choose Group by above.");
              }}
            />
            <Seg label="Marks" value={p.showMarks} options={[[true, "On photos"], [false, "Hidden"]]} onPick={p.onShowMarks} />
            <Seg label="Titles" value={showTitles} options={[[true, "Under photos"], [false, "Hidden"]]} onPick={saveShowTitles} />
            <Seg label="Tool bar" value={showTools} options={[[true, "Show tools"], [false, "Hidden"]]} onPick={saveShowToolBar} />
          </div>
        </Popover>
      )}
    </div>
  );
}

/** Sub-albums of the album shown: true or false, or null when the filter shows no album. */
export function subAlbumsOf(f: Filter | null): boolean | null {
  const rule = f?.root.items.find((it) => it.node.type === "rule" && it.node.kind === "in_album")?.node as FilterRule | undefined;
  return rule ? rule.include_sub_albums !== false : null;
}

/** The filter with its album rules including (or leaving out) their sub-albums. */
export function withSubAlbums(f: Filter, on: boolean): Filter {
  return {
    ...f,
    root: {
      ...f.root,
      items: f.root.items.map((it) => (it.node.type === "rule" && it.node.kind === "in_album" ? { ...it, node: { ...it.node, include_sub_albums: on } } : it)),
    },
  };
}
