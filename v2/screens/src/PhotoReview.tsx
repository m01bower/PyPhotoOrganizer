/**
 * Photo Review (Spec 7): menu bar on top (D-41); sidebar on the left; tabs, filter bar, view buttons and grid in the
 * middle; the details panel on the right (what you have chosen goes on the right).
 * Each tab keeps its sidebar node, filter bar, grouping, order and selection (filters viewer tabs).
 */
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { ApiCallError, call } from "./api/client";
import { GROUP_LEVEL_WORDS, GROUP_SECTIONS, combineFilters, makeFilter } from "./api/filters";
import type { ColourLabel, Filter, GroupLevel, SavedFilterInfo, ViewerTab } from "./api/types";
import { DetailsPanel, type Staged } from "./components/DetailsPanel";
import { KeysHelp, PhotoMenu, SavedFiltersWindow, TabsBar } from "./components/Dialogs";
import { FilterBar } from "./components/FilterBar";
import { FilterWindow } from "./components/FilterWindow";
import { LargeView } from "./components/LargeView";
import { ImportWindow, type ImportView } from "./import/ImportWindow";
import { InterruptedImport } from "./import/InterruptedImport";
import { MenuBar, type MenuItem, type Menus } from "./components/MenuBar";
import { Popover } from "./components/Popover";
import { GRID_SIZES, PhotoGrid, type GridSize } from "./components/PhotoGrid";
import { Sidebar, pickKey, type Pick } from "./components/Sidebar";
import { NoticeArea, useNotices } from "./state/notices";
import { photoStore } from "./state/photoStore";
import { EMPTY_SELECTION, clickSelect, moveFocus, selectMany, targetIds, type Selection } from "./state/selection";
import { sortFor, useGridData, type GridGroup } from "./state/useGridData";
import { useMarks } from "./state/useMarks";
import { useTheme } from "./theme/useTheme";
import { useExportScreens } from "./export/useExportScreens";
import type { MapScreen } from "./map/MapWindow";
import { useSimilar } from "./similar/useSimilar";
import { useEditScreens } from "./edit/useEditScreens";
import { useUtilitiesScreens } from "./utilities/useUtilitiesScreens";
import { useMigrationScreen } from "./migration/useMigrationScreen";
import { usePeopleScreens } from "./people/usePeopleScreens";
import { useSettingsScreens } from "./settings/useSettingsScreens";
import { SETTINGS_PAGES } from "./settings/SettingsWindow";
import { useAlbumScreens } from "./albums/useAlbumScreens";
import { useDeleteScreens } from "./delete/useDeleteScreens";
import { useReviewScreens } from "./review/useReviewScreens";
import { useHelp } from "./help/useHelp";

const MapWindow = lazy(() => import("./map/MapWindow").then((m) => ({ default: m.MapWindow })));
// L1 Album export: Albums › Export to a photo frame…
const ExportWindow = lazy(() => import("./albumexport/ExportWindow").then((m) => ({ default: m.ExportWindow })));

interface View {
  title: string;
  nodeRef: string | null;
  nodeFilter: Filter | null;
  barFilter: Filter | null;
  groupBy: GroupLevel[];
  newestFirst: boolean;
  activeKey: string | null;
}

const START_VIEW: View = {
  title: "All photos",
  nodeRef: "library:all",
  nodeFilter: null,
  barFilter: null,
  groupBy: ["day"],
  newestFirst: false,
  activeKey: "library:all",
};

const SIZE_KEY = "pyphoto.gridSize";

function readSize(): GridSize {
  const v = typeof localStorage !== "undefined" ? localStorage.getItem(SIZE_KEY) : null;
  return v === "small" || v === "large" ? v : "medium";
}

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

const ALL_ISSUES = [
  "no_date", "partial_date", "dates_disagree", "sidecar_conflict", "likely_duplicate", "similar_stack", "before_1900",
  "places_disagree", "midnight", "lone_date", "batch_stamped_time", "stale_sidecar", "sidecar_date_from_modified",
  "unset_clock", "impossible_date", "outlier", "metadata_conflict",
] as const;

/**
 * Menu commands other windows send as pyphoto:menu events (Help pages' "Open …" buttons), to the
 * menu and item label they run (D-41: the page's menu bar is the only one).
 */
export const MENU_COMMANDS: Record<string, [string, string]> = {
  "file.import": ["Import", "Import…"],
  "file.waiting-for-approval": ["Import", "Waiting for approval"],
  "file.import-history": ["Import", "Import history"],
  "file.utilities": ["Import", "Utilities…"],
  "file.settings": ["Settings", "Appearance"],
  "filter.window": ["Review", "Filter window…"],
  "view.grid": ["Review", "Photo grid"],
  "view.map": ["Review", "Map"],
  "actions.needs-review": ["Review", "Needs review"],
  "actions.duplicates": ["Review", "Duplicates"],
  "file.delete-vault": ["Review", "Delete vault"],
  "albums.editor": ["Albums", "Album editor…"],
};
/** The old name, still imported by src/help's test. */
export const DESKTOP_COMMANDS = MENU_COMMANDS;

export function PhotoReview() {
  const { notify, fail } = useNotices();
  const theme = useTheme();
  const [view, setView] = useState<View>(START_VIEW);
  const [tabs, setTabs] = useState<ViewerTab[]>([]);
  const [activeTab, setActiveTab] = useState<number | null>(null);
  const [selection, setSelection] = useState<Selection>(EMPTY_SELECTION);
  const [size, setSize] = useState<GridSize>(readSize);
  const [folded, setFolded] = useState<Set<string>>(new Set());
  const [large, setLarge] = useState<{ ids: number[]; start: number } | null>(null);
  const [filterWindow, setFilterWindow] = useState(false);
  const [dialog, setDialog] = useState<null | "saved" | "keys">(null);
  const [importView, setImportView] = useState<ImportView | null>(null);
  const [staged, setStaged] = useState<Staged>({});
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [mapScreen, setMapScreen] = useState<MapScreen | null>(null);
  const [exportOpen, setExportOpen] = useState(false); // L1 Album export
  const [sideToken, setSideToken] = useState(0);
  const [showDetails, setShowDetails] = useState(true);
  const [showSidebar, setShowSidebar] = useState(true);
  const [groupPicker, setGroupPicker] = useState(false);
  const [themePicker, setThemePicker] = useState(false);
  const cols = useRef(4);

  const filter = useMemo(() => combineFilters(view.nodeFilter, view.barFilter), [view.nodeFilter, view.barFilter]);
  const data = useGridData(filter, view.groupBy, view.newestFirst);

  const refreshPhotos = useCallback(
    async (ids: number[]) => {
      if (ids.length > 60) {
        data.reload();
        return;
      }
      const details = await Promise.all(ids.map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null)));
      photoStore.put(details.filter((d): d is NonNullable<typeof d> => !!d).map((d) => d.summary));
      setSideToken((t) => t + 1);
    },
    [data],
  );
  const marks = useMarks(useCallback(() => data.reload(), [data]));
  // L4 Similar photos: stacks, compare side by side, look-alikes (src/similar).
  const similar = useSimilar({ focusId: selection.focus, onChanged: data.reload, onOpenLarge: (ids, start) => setLarge({ ids, start }) });
  // C12/C16 Edit view and Underwater fix: keys E and U, Review › Edit and Underwater fix (src/edit).
  const editScreens = useEditScreens({ ids: targetIds(selection), focus: selection.focus, onChanged: data.reload });

  // --- tabs -------------------------------------------------------------------------------
  const viewFromTab = useCallback(async (t: ViewerTab): Promise<View> => {
    let nodeFilter: Filter | null = null;
    if (t.node_ref) {
      try {
        nodeFilter = await call("filters/get_node_filter", { node_ref: t.node_ref });
      } catch {
        nodeFilter = null;
      }
    }
    return {
      title: t.title,
      nodeRef: t.node_ref,
      nodeFilter,
      barFilter: t.filter,
      groupBy: t.group_by,
      newestFirst: t.sort.some((s) => s.field === "date_taken" && s.descending),
      activeKey: t.node_ref,
    };
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const page = await call("filters/list_viewer_tabs", { page_size: 50 });
        let list = page.items;
        if (!list.length) {
          let groupBy: GroupLevel[] = ["day"];
          try {
            groupBy = (await call("filters/get_filter_defaults", {})).default_group_by.slice(0, 2);
          } catch {
            /* keep day */
          }
          list = [await call("filters/create_viewer_tab", { tab: { title: "All photos", node_ref: "library:all", group_by: groupBy } })];
        }
        setTabs(list);
        setActiveTab(list[0].tab_id);
        setView(await viewFromTab(list[0]));
        if (list[0].selection.length) setSelection(selectMany(list[0].selection));
      } catch (e) {
        fail(e, "Tabs");
      }
    })();
  }, [viewFromTab, fail]);

  // Keep the tab as it is now (debounced).
  useEffect(() => {
    if (activeTab === null) return;
    const t = setTimeout(() => {
      call("filters/update_viewer_tab", {
        tab_id: activeTab,
        changes: {
          title: view.title,
          node_ref: view.nodeRef,
          filter: view.barFilter,
          group_by: view.groupBy.slice(0, 2),
          sort: sortFor(view.newestFirst) ?? [],
        },
      })
        .then((saved) => setTabs((ts) => ts.map((x) => (x.tab_id === saved.tab_id ? saved : x))))
        .catch(() => undefined);
    }, 400);
    return () => clearTimeout(t);
  }, [view, activeTab]);

  const saveSelection = useCallback(() => {
    if (activeTab === null) return;
    void call("filters/update_viewer_tab", {
      tab_id: activeTab,
      changes: { selection: [...selection.ids].slice(0, 10000), scroll_anchor: selection.focus },
    }).catch(() => undefined);
  }, [activeTab, selection]);

  const switchTab = useCallback(
    async (id: number) => {
      if (id === activeTab) return;
      saveSelection();
      try {
        const page = await call("filters/list_viewer_tabs", { page_size: 50 });
        setTabs(page.items);
        const t = page.items.find((x) => x.tab_id === id);
        if (!t) return;
        setActiveTab(id);
        setView(await viewFromTab(t));
        setSelection(t.selection.length ? { ...selectMany(t.selection), focus: t.scroll_anchor ?? t.selection[t.selection.length - 1] } : EMPTY_SELECTION);
        setStaged({});
      } catch (e) {
        fail(e, "Switching tab");
      }
    },
    [activeTab, saveSelection, viewFromTab, fail],
  );

  const newTab = useCallback(
    async (v: View = { ...START_VIEW, groupBy: view.groupBy }) => {
      saveSelection();
      try {
        const position = tabs.findIndex((t) => t.tab_id === activeTab) + 1;
        const t = await call("filters/create_viewer_tab", {
          tab: { title: v.title, node_ref: v.nodeRef, filter: v.barFilter, group_by: v.groupBy.slice(0, 2), sort: sortFor(v.newestFirst) ?? [] },
          position: position > 0 ? position : null,
        });
        const page = await call("filters/list_viewer_tabs", { page_size: 50 });
        setTabs(page.items);
        setActiveTab(t.tab_id);
        setView(v);
        setSelection(EMPTY_SELECTION);
      } catch (e) {
        fail(e, "New tab");
      }
    },
    [tabs, activeTab, view.groupBy, saveSelection, fail],
  );

  const closeTab = useCallback(
    async (id: number) => {
      if (tabs.length === 1) {
        notify("This is the last tab, so it stays open. Open another with + first.");
        return;
      }
      try {
        await call("filters/delete_viewer_tab", { tab_id: id });
        const rest = tabs.filter((t) => t.tab_id !== id);
        setTabs(rest);
        if (id === activeTab) {
          const t = rest[0];
          setActiveTab(t.tab_id);
          setView(await viewFromTab(t));
          setSelection(EMPTY_SELECTION);
        }
      } catch (e) {
        fail(e, "Close tab");
      }
    },
    [tabs, activeTab, viewFromTab, notify, fail],
  );

  // --- sidebar ----------------------------------------------------------------------------
  const onPick = useCallback(
    async (p: Pick, inNewTab: boolean) => {
      let next: View;
      if (p.kind === "node") {
        try {
          const f = await call("filters/get_node_filter", { node_ref: p.ref });
          next = { ...view, title: p.label, nodeRef: p.ref, nodeFilter: f, barFilter: null, activeKey: pickKey(p) };
        } catch (e) {
          fail(e, p.label);
          return;
        }
      } else {
        next = { ...view, title: p.label, nodeRef: null, nodeFilter: null, barFilter: makeFilter([p.rule]), activeKey: pickKey(p) };
      }
      if (inNewTab) await newTab(next);
      else {
        setView(next);
        setSelection(EMPTY_SELECTION);
        setStaged({});
      }
    },
    [view, newTab, fail],
  );

  // --- selection --------------------------------------------------------------------------
  const order = data.order;
  const onPhotoClick = useCallback(
    (id: number, e: MouseEvent) => {
      setSelection((s) => clickSelect(s, id, order(), { shift: e.shiftKey, ctrl: e.ctrlKey || e.metaKey }));
      setStaged({});
    },
    [order],
  );

  const openLarge = useCallback(
    (id?: number) => {
      const start = id ?? selection.focus ?? [...selection.ids][0];
      if (start === undefined || start === null) {
        notify("Choose a photo first: click one in the grid, then press Space.");
        return;
      }
      const all = order();
      const ids = selection.ids.size > 1 && selection.ids.has(start) ? all.filter((x) => selection.ids.has(x)) : all;
      setLarge({ ids: ids.length ? ids : [start], start });
    },
    [selection, order, notify],
  );

  const onSelectGroup = useCallback(
    async (g: GridGroup, on: boolean) => {
      try {
        const ids: number[] = [];
        let cursor: string | null = null;
        do {
          const page: { items: number[]; next_cursor: string } = await call("filters/list_group_photo_ids", { filter, group_by: view.groupBy, groups: [g.keys], cursor, page_size: 2000 });
          ids.push(...page.items);
          cursor = page.next_cursor || null;
        } while (cursor && ids.length < 10000);
        setSelection((s) => {
          if (on) return selectMany(ids, s);
          const left = new Set(s.ids);
          ids.forEach((i) => left.delete(i));
          return { ...s, ids: left };
        });
      } catch (e) {
        fail(e, "Selecting the group");
      }
    },
    [filter, view.groupBy, fail],
  );

  const nextIssue = useCallback(async () => {
    try {
      const withIssue = combineFilters(filter, makeFilter([{ type: "rule", kind: "issue", issues: [...ALL_ISSUES] }]));
      const page = await call("filters/list_photos", { filter: withIssue, sort: sortFor(view.newestFirst), page_size: 1000 });
      if (!page.items.length) {
        notify("No photo here has an issue.", "done");
        return;
      }
      photoStore.put(page.items);
      const all = order();
      const at = selection.focus === null ? -1 : all.indexOf(selection.focus);
      const later = page.items.find((p) => all.indexOf(p.photo_id) > at && p.photo_id !== selection.focus);
      const next = (later ?? page.items[0]).photo_id;
      setSelection({ ids: new Set([next]), anchor: next, focus: next });
    } catch (e) {
      fail(e, "Next photo with an issue");
    }
  }, [filter, view.newestFirst, order, selection.focus, notify, fail]);

  const applyStaged = useCallback(async () => {
    const ids = [...selection.ids];
    if (staged.rating !== undefined) await marks.setRating(ids, staged.rating);
    if (staged.colour !== undefined) await marks.setColour(ids, staged.colour);
    setStaged({});
  }, [selection.ids, staged, marks]);

  /** Ctrl +, Ctrl − and Ctrl 0 step the size; the size buttons pick one. Kept on this device. */
  const changeSize = useCallback((dir: 1 | -1 | 0 | GridSize) => {
    setSize((s) => {
      const next = typeof dir === "string" ? dir : dir === 0 ? "medium" : GRID_SIZES[Math.max(0, Math.min(2, GRID_SIZES.indexOf(s) + dir))];
      try {
        localStorage.setItem(SIZE_KEY, next);
      } catch {
        /* not kept */
      }
      return next;
    });
  }, []);

  const notBuilt = useCallback((what: string) => notify(`${what} is not built in the screens yet.`), [notify]);

  const search = useCallback(
    async (text: string) => {
      if (!text.trim()) {
        notify("Type what you are looking for: a place, a year, a tag, an album or a camera.");
        return;
      }
      try {
        const found = await call("filters/find_photos", { text, page_size: 1 });
        setView((v) => ({ ...v, title: `Search: ${text}`, nodeRef: null, nodeFilter: null, barFilter: found.filter, activeKey: null }));
        setSelection(EMPTY_SELECTION);
      } catch (e) {
        fail(e, "Search");
      }
    },
    [notify, fail],
  );

  // --- keys -------------------------------------------------------------------------------
  const keyState = useRef({ selection, large, filterWindow, dialog, staged, importView });
  keyState.current = { selection, large, filterWindow, dialog, staged, importView };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const st = keyState.current;
      if (st.large || st.filterWindow || st.dialog || st.importView || isTyping(e.target) || document.querySelector(".popover, .map-overlay, .ae-window, .st-window")) return;
      const ctrl = e.ctrlKey || e.metaKey;
      const ids = targetIds(st.selection);
      const many = st.selection.ids.size > 1;
      if (e.key === "Delete") { e.preventDefault(); deleteScreens.openDeleteMarked(ctrl ? [] : ids); return; } // Delete and Ctrl+Delete: never without the window
      let handled = true;
      if (ctrl) {
        if (e.key === "f" || e.key === "F") setFilterWindow(true);
        else if (e.key === "k" || e.key === "K") document.getElementById("search-box")?.focus();
        else if (e.key === "+" || e.key === "=") changeSize(1);
        else if (e.key === "-" || e.key === "_") changeSize(-1);
        else if (e.key === "0") changeSize(0);
        else if (e.key === "z" || e.key === "Z") void marks.undo();
        else if (e.key === ",") settingsScreens.open();
        else if (e.key === "a" || e.key === "A") setSelection(selectMany(order()));
        else if (e.key === "i" || e.key === "I") setImportView("start");
        else handled = false;
      } else if (e.key === "ArrowRight") setSelection((s) => moveFocus(s, order(), 1, e.shiftKey));
      else if (e.key === "ArrowLeft") setSelection((s) => moveFocus(s, order(), -1, e.shiftKey));
      else if (e.key === "ArrowDown") setSelection((s) => moveFocus(s, order(), cols.current, e.shiftKey));
      else if (e.key === "ArrowUp") setSelection((s) => moveFocus(s, order(), -cols.current, e.shiftKey));
      else if (e.key === "Escape") {
        setSelection(EMPTY_SELECTION);
        setStaged({});
      } else if (e.key === " ") openLarge();
      else if (/^[0-5]$/.test(e.key)) {
        if (many) setStaged({ ...st.staged, rating: Number(e.key) });
        else void marks.setRating(ids, Number(e.key));
      } else if (e.key === "f" || e.key === "F") void marks.toggleFavourite(ids);
      else if (e.key === "d" || e.key === "D") void marks.toggleRedX(ids);
      else if (e.key === "n" || e.key === "N") void nextIssue();
      else if (e.key === "?") setDialog("keys");
      else if (e.key === "e" || e.key === "E") editScreens.openEdit();
      else if (e.key === "u" || e.key === "U") editScreens.openUnderwater();
      else if (e.key === "c" || e.key === "C") similar.compare();
      else if (e.key === "a" || e.key === "A") albumScreens.addToAlbum();
      else if (e.key === "m" || e.key === "M") setMapScreen("map");
      else if (e.key === "Enter" && many && (st.staged.rating !== undefined || st.staged.colour !== undefined)) void applyStaged();
      else handled = false;
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [order, openLarge, changeSize, marks, nextIssue, notBuilt, applyStaged, similar.compare]);

  // Other windows (Help pages) send menu commands as pyphoto:menu events; each runs its menu item.
  const menusRef = useRef<Menus>({});
  useEffect(() => {
    const onMenu = (e: Event) => {
      const command = (e as CustomEvent<string>).detail;
      if (command === "file.utilities") return; // the Utilities screens listen for it themselves
      const target = MENU_COMMANDS[command];
      if (!target) return;
      const [menu, label] = target;
      const find = (items: (MenuItem | "-")[] | undefined): MenuItem | undefined => {
        for (const it of items ?? []) {
          if (it === "-") continue;
          if (it.label === label) return it;
          const inner = find(it.children);
          if (inner) return inner;
        }
        return undefined;
      };
      const item = find(menusRef.current[menu]) ?? Object.values(menusRef.current).map(find).find(Boolean);
      item?.run();
    };
    window.addEventListener("pyphoto:menu", onMenu);
    return () => window.removeEventListener("pyphoto:menu", onMenu);
  }, []);

  /** Review › Photo grid: close whatever covers the grid and go back to it. */
  const showGrid = useCallback(() => {
    setImportView(null);
    setMapScreen(null);
    setDialog(null);
    setFilterWindow(false);
    setExportOpen(false);
    setGroupPicker(false);
  }, []);

  // --- menus ------------------------------------------------------------------------------
  const groupItems = (level: 0 | 1): (MenuItem | "-")[] => {
    const current = view.groupBy[level];
    const items: (MenuItem | "-")[] = [
      {
        label: level === 0 ? "No groups" : "No second level",
        checked: !current,
        run: () => setView((v) => ({ ...v, groupBy: v.groupBy.slice(0, level) })),
      },
    ];
    for (const sec of GROUP_SECTIONS) {
      items.push({ label: sec.title, heading: true, run: () => undefined });
      for (const lv of sec.levels) {
        items.push({
          label: GROUP_LEVEL_WORDS[lv] ?? lv,
          checked: current === lv,
          run: () =>
            setView((v) => {
              if (level === 1 && !v.groupBy[0]) {
                notify("Choose Group by first; Then by adds a second level under it.");
                return v;
              }
              const g = [...v.groupBy.slice(0, level), lv].filter((x, i, a) => a.indexOf(x) === i);
              return { ...v, groupBy: level === 0 && v.groupBy[1] && v.groupBy[1] !== lv ? [lv, v.groupBy[1]] : g };
            }),
        });
      }
    }
    return items;
  };

  // L5 export and check-out: Albums › Export… and Checked-out photos (src/export).
  const exportScreens = useExportScreens(targetIds(selection));
  // L2 Utilities window: Import › Utilities…, and the scheduler notice at start (src/utilities).
  const utilitiesScreens = useUtilitiesScreens(targetIds(selection), () => setImportView("history"));
  // L9 Migration: Import › Migrate from 2.x… (src/migration).
  const migrationScreen = useMigrationScreen();
  // CC-004 People: Settings › People… and Review › Set owner… (src/people).
  const peopleScreens = usePeopleScreens(targetIds(selection), data.reload);
  // The Settings window: the Settings menu, Ctrl+, and links from other windows (src/settings).
  const settingsScreens = useSettingsScreens(theme);
  // C9 Albums: Album editor…, New album…, Add to album… (A) and Save as album… (src/albums).
  const albumScreens = useAlbumScreens({ selectedIds: targetIds(selection), filter, onChanged: () => { data.reload(); setSideToken((t) => t + 1); }, onOpenLarge: (ids, start) => setLarge({ ids, start }) });
  const deleteScreens = useDeleteScreens({ onChanged: data.reload });
  // C11/C4 Needs review, Duplicates and Duplicate rules… (src/review).
  const reviewScreens = useReviewScreens({ onChanged: data.reload, onOpenLarge: (ids, start) => setLarge({ ids, start }), onOpenSimilar: similar.openList, onLocationReview: () => setMapScreen("review"), sidebarShown: showSidebar });
  // Help: F1 in any window, Help › Help, Copy or Move: your originals, Show log folder (src/help).
  const help = useHelp();

  // D-41: one menu bar, five menus. View choices are the buttons above the grid.
  const menus: Menus = (menusRef.current = {
    Import: [
      { label: "Import…", keys: "Ctrl+I", run: () => setImportView("start") },
      { label: "Waiting for approval", run: () => setImportView("waiting") },
      { label: "Import history", run: () => setImportView("history") },
      "-",
      { label: "Utilities…", run: () => utilitiesScreens.open() },
      ...migrationScreen.menuItems,
    ],
    Review: [
      { label: "Photo grid", run: showGrid },
      { label: "Large photo", keys: "Space", run: () => openLarge() },
      "-",
      { label: "Needs review", run: reviewScreens.openNeedsReview },
      { label: "Duplicates", run: reviewScreens.openDuplicates },
      { label: "Duplicate rules…", run: reviewScreens.openRules },
      { label: "Similar photos", run: similar.openList },
      { label: "Location review", run: () => setMapScreen("review") },
      "-",
      { label: "Filter window…", keys: "Ctrl+F", run: () => setFilterWindow(true) },
      { label: "Saved filters…", run: () => setDialog("saved") },
      "-",
      { label: "Edit", keys: "E", run: editScreens.openEdit },
      { label: "Underwater fix", keys: "U", run: editScreens.openUnderwater },
      { label: "Compare side by side", keys: "C", run: similar.compare },
      ...peopleScreens.actionItems,
      { label: "Map", keys: "M", run: () => setMapScreen("map") },
      "-",
      { label: "Delete marked photos…", keys: "Ctrl+Del", run: () => deleteScreens.openDeleteMarked() },
      { label: "Delete vault", run: deleteScreens.openVault },
    ],
    Albums: [
      { label: "Album editor…", run: albumScreens.editor },
      { label: "New album…", run: albumScreens.newAlbum },
      { label: "Add to album…", keys: "A", run: albumScreens.addToAlbum },
      { label: "Save as album…", run: albumScreens.saveAsAlbum },
      "-",
      { label: "Export to a photo frame…", run: () => setExportOpen(true) },
      ...exportScreens.menuItems,
    ],
    Settings: [
      ...SETTINGS_PAGES.map((p) => ({ label: p.label, keys: p.key === "appearance" ? "Ctrl+," : undefined, run: () => settingsScreens.open(p.key) })),
      "-",
      ...peopleScreens.settingsItems,
    ],
    Help: [
      { label: "Help", keys: "F1", run: () => help.open() },
      { label: "Keyboard shortcuts", keys: "?", run: () => setDialog("keys") },
      { label: "Copy or Move: your originals", run: () => help.open("copy-or-move") },
      help.logFolderItem,
    ],
  });

  // --- render -----------------------------------------------------------------------------
  const selectedIds = [...selection.ids];
  const shown = data.total;
  const ctxIds = targetIds(selection);

  return (
    <div className={`app${showSidebar ? "" : " no-sidebar"}${showDetails ? "" : " no-details"}`}>
      <MenuBar menus={menus} onSearch={search} />
      {showSidebar && (
        <Sidebar
          activeKey={reviewScreens.activeKey ?? view.activeKey}
          onPick={(p, inNewTab) => reviewScreens.pickFromSidebar(p) || void onPick(p, inNewTab)}
          refreshToken={sideToken}
        />
      )}
      <main className="centre">
        <TabsBar tabs={tabs} active={activeTab} onSelect={(id) => void switchTab(id)} onClose={(id) => void closeTab(id)} onNew={() => void newTab()} />
        <FilterBar
          filter={view.barFilter}
          effective={filter}
          onChange={(f) => {
            setView((v) => ({ ...v, barFilter: f }));
            setSelection(EMPTY_SELECTION);
          }}
          onOpenWindow={() => setFilterWindow(true)}
          onSaved={() => setSideToken((t) => t + 1)}
        />
        <div className="grid-head">
          <strong className="grid-title">{view.title}</strong>
          <span className="muted">{shown === null ? "" : `${shown.toLocaleString()} photo${shown === 1 ? "" : "s"}`}</span>
          <span className="spacer" />
          <div className="view-bar" role="toolbar" aria-label="View">
            <div className="shortcut-wrap">
              <button className="btn ghost" aria-expanded={groupPicker} onClick={() => setGroupPicker((g) => !g)}>
                ▤ {view.groupBy.length ? `By ${view.groupBy.map((g) => (GROUP_LEVEL_WORDS[g] ?? g).toLowerCase()).join(", then ")}` : "No groups"} ⌄
              </button>
              {groupPicker && (
                <Popover onClose={() => setGroupPicker(false)} className="right group-picker" label="Group by">
                  <div className="group-cols">
                    {([0, 1] as const).map((level) => (
                      <ul key={level} className="menu-list-inline">
                        <li className="menu-heading">{level === 0 ? "Group by" : "Then by"}</li>
                        {groupItems(level).map((it, i) =>
                          it === "-" ? null : it.heading ? (
                            <li key={i} className="menu-subheading">
                              {it.label}
                            </li>
                          ) : (
                            <li key={i}>
                              <button className="menu-item" aria-checked={it.checked} role="menuitemradio" onClick={it.run}>
                                <span className="menu-check">{it.checked ? "✓" : ""}</span>
                                {it.label}
                              </button>
                            </li>
                          ),
                        )}
                      </ul>
                    ))}
                  </div>
                  <button className="btn" onClick={() => setView((v) => ({ ...v, groupBy: ["city", "day"] }))}>
                    Group by place then day
                  </button>
                </Popover>
              )}
            </div>
            <div className="seg" role="group" aria-label="Order">
              <button className={!view.newestFirst ? "on" : ""} aria-pressed={!view.newestFirst} onClick={() => setView((v) => ({ ...v, newestFirst: false }))}>
                Oldest first
              </button>
              <button className={view.newestFirst ? "on" : ""} aria-pressed={view.newestFirst} onClick={() => setView((v) => ({ ...v, newestFirst: true }))}>
                Newest first
              </button>
            </div>
            <div className="seg sizes" role="group" aria-label="Thumbnail size">
              {GRID_SIZES.map((s) => (
                <button key={s} className={size === s ? "on" : ""} aria-pressed={size === s} aria-label={`${s} thumbnails`} title={`${s} thumbnails`} onClick={() => changeSize(s)}>
                  <span className={`size-icon s-${s}`} />
                </button>
              ))}
            </div>
            <button className={`btn ghost${showSidebar ? " on" : ""}`} aria-label="Show or hide the sidebar" aria-pressed={showSidebar} onClick={() => setShowSidebar((s) => !s)}>
              ◧ Sidebar
            </button>
            <button className={`btn ghost${showDetails ? " on" : ""}`} aria-label="Show or hide the details" aria-pressed={showDetails} onClick={() => setShowDetails((s) => !s)}>
              ◨ Details
            </button>
            <div className="shortcut-wrap">
              <button className="btn ghost" aria-expanded={themePicker} onClick={() => setThemePicker((t) => !t)}>
                ◐ Theme ⌄
              </button>
              {themePicker && (
                <Popover onClose={() => setThemePicker(false)} className="right" label="Theme">
                  <ul className="menu-list-inline">
                    {(
                      [
                        ["system", "Match the system"],
                        ["dark", "Dark"],
                        ["light", "Light"],
                      ] as const
                    ).map(([choice, label]) => (
                      <li key={choice}>
                        <button
                          className="menu-item"
                          role="menuitemradio"
                          aria-checked={theme.choice === choice}
                          onClick={() => {
                            theme.setChoice(choice);
                            setThemePicker(false);
                          }}
                        >
                          <span className="menu-check">{theme.choice === choice ? "✓" : ""}</span>
                          {label}
                        </button>
                      </li>
                    ))}
                  </ul>
                </Popover>
              )}
            </div>
          </div>
        </div>
        <div
          className="grid-area"
          onContextMenu={(e) => {
            if ((e.target as HTMLElement).closest(".cell")) return;
            e.preventDefault();
            changeSize(size === "large" ? -1 : 1);
            notify(`Thumbnails: ${size === "large" ? "medium" : size === "small" ? "medium" : "large"} (Ctrl + and Ctrl − change the size)`);
          }}
        >
          {data.error instanceof ApiCallError && <div className="grid-error">{data.error.plain}</div>}
          <PhotoGrid
            data={data}
            size={size}
            selection={selection}
            folded={folded}
            grouped={view.groupBy.length > 0}
            onPhotoClick={onPhotoClick}
            onOpen={(id) => openLarge(id)}
            onContextMenu={(id, e) => {
              e.preventDefault();
              if (!selection.ids.has(id)) setSelection(clickSelect(selection, id, order()));
              setMenu({ x: e.clientX, y: e.clientY });
            }}
            onFold={(k) =>
              setFolded((f) => {
                const n = new Set(f);
                if (n.has(k)) n.delete(k);
                else n.add(k);
                return n;
              })
            }
            onSelectGroup={(g, on) => void onSelectGroup(g, on)}
            onColumns={(c) => (cols.current = c)}
          />
        </div>
        {selection.ids.size >= 2 && (
          <div className="selection-bar" role="region" aria-label="Selection">
            <strong className="accent">{selection.ids.size} selected</strong>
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
            <button className="btn ghost" onClick={() => (staged.rating !== undefined || staged.colour !== undefined ? setStaged({}) : setSelection(EMPTY_SELECTION))}>
              Cancel
            </button>
            <button
              className="btn primary"
              onClick={() =>
                staged.rating === undefined && staged.colour === undefined
                  ? notify("Choose stars (1–5) or a colour label first; they wait here for Apply.")
                  : void applyStaged()
              }
            >
              Apply to {selection.ids.size} photos
            </button>
          </div>
        )}
      </main>
      {showDetails && (
        <DetailsPanel
          ids={selectedIds}
          focus={selection.focus}
          marks={marks}
          staged={staged}
          onStage={setStaged}
          onOpenLarge={(id) => openLarge(id)}
          onNextIssue={() => void nextIssue()}
          onChanged={(ids) => void refreshPhotos(ids)}
        />
      )}
      {large && (
        <LargeView
          ids={large.ids}
          startId={large.start}
          marks={marks}
          onChanged={(ids) => void refreshPhotos(ids)}
          onClose={(last) => {
            setLarge(null);
            setSelection((s) => (s.ids.size > 1 ? { ...s, focus: last } : { ids: new Set([last]), anchor: last, focus: last }));
          }}
        />
      )}
      {filterWindow && (
        <FilterWindow
          initial={view.barFilter}
          base={view.nodeFilter}
          onClose={() => setFilterWindow(false)}
          onShow={(f) => {
            setView((v) => ({ ...v, barFilter: f }));
            setSelection(EMPTY_SELECTION);
            setFilterWindow(false);
          }}
        />
      )}
      {dialog === "saved" && (
        <SavedFiltersWindow
          onClose={() => setDialog(null)}
          onOpen={(f: SavedFilterInfo) => {
            setDialog(null);
            void onPick({ kind: "node", ref: `filter:${f.filter_id}`, label: f.name }, false);
          }}
        />
      )}
      {dialog === "keys" && <KeysHelp onClose={() => setDialog(null)} />}
      <InterruptedImport onShow={() => setImportView("running")} />
      {importView && (
        <ImportWindow
          key={importView}
          initial={importView}
          onClose={() => setImportView(null)}
          onShowPhotos={(f, title) => {
            setView((v) => ({ ...v, title, nodeRef: null, nodeFilter: null, barFilter: f, activeKey: null }));
            setSelection(EMPTY_SELECTION);
            setImportView(null);
          }}
          onOpenUtilities={() => {
            setImportView(null);
            utilitiesScreens.open();
          }}
          onOpenSettings={(page) => {
            setImportView(null);
            settingsScreens.open(page);
          }}
        />
      )}
      {menu && (
        <PhotoMenu
          x={menu.x}
          y={menu.y}
          count={ctxIds.length}
          onClose={() => setMenu(null)}
          actions={{
            setRating: (n) => void marks.setRating(ctxIds, n),
            setColour: (c: ColourLabel | null) => void marks.setColour(ctxIds, c),
            favourite: () => void marks.toggleFavourite(ctxIds),
            redX: () => void marks.toggleRedX(ctxIds),
            openLarge: () => openLarge(ctxIds[0]),
            addToAlbum: albumScreens.addToAlbum,
            deleteMarked: () => deleteScreens.openDeleteMarked(ctxIds),
            notBuilt,
          }}
        />
      )}
      {mapScreen && (
        <Suspense fallback={<div className="map-overlay" />}>
          <MapWindow
            start={mapScreen}
            query={filter as Record<string, unknown> | null}
            onUseArea={(b) => {
              const area = makeFilter([{ type: "rule", kind: "gps_area", area: { shape: "box", ...b } }]);
              setView((v) => ({ ...v, barFilter: combineFilters(v.barFilter, area) }));
              setMapScreen(null);
            }}
            onOpenPhotos={(ids, start) => setLarge({ ids, start: ids[start] })}
            onClose={() => setMapScreen(null)}
          />
        </Suspense>
      )}
      {exportScreens.element}
      {exportOpen && (
        <Suspense fallback={<div className="ae-window" />}>
          <ExportWindow onClose={() => setExportOpen(false)} />
        </Suspense>
      )}
      {similar.element}
      {editScreens.element}
      {utilitiesScreens.element}
      {migrationScreen.element}
      {peopleScreens.element}
      {settingsScreens.element}
      {albumScreens.element}
      {deleteScreens.element}
      {reviewScreens.element}
      {help.element}
      <NoticeArea />
    </div>
  );
}

