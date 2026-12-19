/**
 * Which group headings of a grid are folded (CC-071), with Expand all and Collapse all, and the view's
 * "When opened" choice: groups expanded (the standard, as before) or collapsed. The choice is kept on this
 * device per view: one for the Photos grid, one per album (as the album's Folders | List switch is).
 * Opening the view again (another album, line, tab or search: `openKey` changes) starts from the choice;
 * the folds the operator makes last while they stay.
 * The folds are kept as "all open except" or "all closed except", so groups that load later (more photos,
 * a reload) follow the state the operator asked for.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { GridGroup } from "./useGridData";

export type GroupsOpen = "expanded" | "collapsed";

const PREFIX = "pyphoto.groupsOpen.";

/** Where a view's choice is kept: "photos", or "album.<id>". */
export function readGroupsOpen(view: string): GroupsOpen {
  try {
    return localStorage.getItem(PREFIX + view) === "collapsed" ? "collapsed" : "expanded";
  } catch {
    return "expanded";
  }
}

export function saveGroupsOpen(view: string, value: GroupsOpen): void {
  try {
    localStorage.setItem(PREFIX + view, value);
  } catch {
    /* this visit only */
  }
}

interface Folds {
  base: GroupsOpen;
  /** The groups that differ from base. */
  except: Set<string>;
}

export function useGroupFolds(groups: GridGroup[], view: string, openKey: unknown) {
  const [choice, setChoiceState] = useState<GroupsOpen>(() => readGroupsOpen(view));
  const [folds, setFolds] = useState<Folds>(() => ({ base: choice, except: new Set() }));
  // A different view (an album) has its own choice; opening anything starts from the choice.
  const seen = useRef<{ view: string; openKey: string } | null>(null);
  const openSig = JSON.stringify(openKey ?? null);
  useEffect(() => {
    if (seen.current && seen.current.view === view && seen.current.openKey === openSig) return;
    seen.current = { view, openKey: openSig };
    const c = readGroupsOpen(view);
    setChoiceState(c);
    setFolds({ base: c, except: new Set() });
  }, [view, openSig]);

  const folded = useMemo(() => {
    if (folds.base === "expanded") return folds.except;
    return new Set(groups.filter((g) => !folds.except.has(g.key)).map((g) => g.key));
  }, [folds, groups]);

  const toggle = useCallback(
    (key: string) =>
      setFolds((f) => {
        const except = new Set(f.except);
        if (except.has(key)) except.delete(key);
        else except.add(key);
        return { ...f, except };
      }),
    [],
  );
  const expandAll = useCallback(() => setFolds({ base: "expanded", except: new Set() }), []);
  const collapseAll = useCallback(() => setFolds({ base: "collapsed", except: new Set() }), []);
  /** The "When opened" choice: kept, and applied now. */
  const setChoice = useCallback(
    (c: GroupsOpen) => {
      saveGroupsOpen(view, c);
      setChoiceState(c);
      setFolds({ base: c, except: new Set() });
    },
    [view],
  );
  const allOpen = folded.size === 0;
  const allClosed = groups.length > 0 && groups.every((g) => folded.has(g.key));
  return { folded, toggle, expandAll, collapseAll, choice, setChoice, allOpen, allClosed };
}

export type GroupFolds = ReturnType<typeof useGroupFolds>;
