/**
 * Photo Review (Spec 7): the top bar on top (tabs to one place each, no drop-down menus); sidebar on the left; tabs, filter bar, view buttons and grid in the
 * middle; the details panel on the right (what you have chosen goes on the right).
 * Each tab keeps its sidebar node, filter bar, grouping, order and selection (filters viewer tabs).
 */
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { ApiCallError, call } from "./api/client";
import { combineFilters, makeFilter } from "./api/filters";
import { Check, PanelLeft, PanelRight, SunMoon, Upload } from "lucide-react";
import { ViewPicker, subAlbumsOf, withSubAlbums } from "./components/ViewPicker";
import { SelectionBar } from "./components/SelectionBar";
import { useIssueNav } from "./state/useIssueNav";
import type { ColourLabel, Filter, GroupLevel, ViewerTab } from "./api/types";
import { DetailsPanel, type Staged } from "./components/DetailsPanel";
import { KeysHelp, PhotoMenu, TabsBar } from "./components/Dialogs";
import { FilterBar } from "./components/FilterBar";
import { FilterWindow } from "./components/FilterWindow";
import { LargeView } from "./components/LargeView";
import { ImportWindow, type ImportView } from "./import/ImportWindow";
import { InterruptedImport } from "./import/InterruptedImport";
import { TopBar, type Place } from "./components/TopBar";
import { Popover } from "./components/Popover";
import { GridEmpty } from "./components/GridEmpty";
import { GRID_SIZES, PhotoGrid, type GridSize } from "./components/PhotoGrid";
import { Sidebar, pickKey, type Pick } from "./components/Sidebar";
import { useSidebarLayout } from "./components/useSidebarLayout";
import { NoticeArea, useNotices } from "./state/notices";
import { photoStore } from "./state/photoStore";
import { useSelectionPrune } from "./state/useSelectionPrune";
import { editedStore } from "./components/Thumb";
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
import { readShowMarks } from "./settings/appearance";
import { useAlbumScreens } from "./albums/useAlbumScreens";
import { useDeleteScreens } from "./delete/useDeleteScreens";
import { useReviewScreens } from "./review/useReviewScreens";
import { useHelp } from "./help/useHelp";
import { JustImportedBanner } from "./import/JustImportedNote";
import { topWindowOpen } from "./state/keyScope";

const MapWindow = lazy(() => import("./map/MapWindow").then((m) => ({ default: m.MapWindow })));
// L1 Album export: the album screen's Export to a photo frame…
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
  nodeFilter: { ...makeFilter(), include_in_review: true }, // All photos: photos in Needs review too (CC-010)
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
 * The commands other windows send as pyphoto:menu events (Help pages' "Open …" buttons, the
 * sidebar's Review lines, Settings, Utilities), each with the one place in the app it opens.
 * There are no menus: the top bar's tabs go to one place each, and every other action lives where
 * it is used (right-click on a photo, the selection bar, the sidebar, the keys).
 */
export const COMMAND_HOMES: Record<string, string> = {
  "view.grid": "the Photos tab",
  "albums.editor": "the Albums tab",
  "file.import": "the Import tab",
  "file.waiting-for-approval": "the Import tab › Waiting for approval",
  "file.import-history": "the Import tab › Import history",
  "file.migrate": "the Import tab › Move over from PyPhotoOrganizer 2.x…",
  "export.checkouts": "the Import tab › Checked-out photos",
  "file.utilities": "the Utilities tab",
  "file.settings": "the Settings gear",
  "settings.disks": "the Settings gear › Archive and disks",
  "settings.holidays": "the Settings gear › Holidays",
  "settings.people": "the Settings gear › People…",
  "help.open": "the ? (Help) at the top right",
  "filter.window": "the filter bar's Filter button (Ctrl+F)",
  "filters.saved": "the Albums tab: saved searches are smart albums now",
  "view.map": "the sidebar's Map (M)",
  "actions.needs-review": "the sidebar's Review › Needs review",
  "actions.duplicates": "the sidebar's Review › Duplicates",
  "review.similar": "the sidebar's Review › Similar photos",
  "review.location": "the sidebar's Review › Location review",
  "file.delete-vault": "the sidebar's Review › Trash › Delete vault (Trash, at In the delete vault)",
  "albums.new": "the Albums tab › New album (also the sidebar's Albums › New album)",
  "albums.add": "right-click a photo › Add to album… (A)",
  "review.edit": "right-click a photo › Edit (E)",
  "review.underwater": "right-click a photo › Underwater fix (U)",
  "review.compare": "right-click a photo › Compare side by side (C)",
  "review.delete": "right-click a photo › Delete marked photos… (Del): Trash, at Marked to delete",
};

/**
 * Where each item of the old drop-down menus (D-41: Import, Review, Albums, Settings, Help) lives
 * now: [old menu, old item, new home]. Nothing is left without a home (a test opens each one).
 */
export const OLD_MENU_HOMES: [string, string, string][] = [
  ["Import", "Import…", "the Import tab (Ctrl+I)"],
  ["Import", "Waiting for approval", "the Import tab › Waiting for approval"],
  ["Import", "Import history", "the Import tab › Import history"],
  ["Import", "Utilities…", "the Utilities tab"],
  ["Import", "Migrate from 2.x…", "the Import tab › Move over from PyPhotoOrganizer 2.x…"],
  ["Review", "Photo grid", "the Photos tab"],
  ["Review", "Large photo", "Space, double-click, or right-click a photo › Open large"],
  ["Review", "Needs review", "the sidebar's Review › Needs review"],
  ["Review", "Duplicates", "the sidebar's Review › Duplicates"],
  ["Review", "Duplicate rules…", "the Rules button inside Duplicates"],
  ["Review", "Similar photos", "the sidebar's Review › Similar photos"],
  ["Review", "Location review", "the sidebar's Review › Location review"],
  ["Review", "Filter window…", "the filter bar's Filter button (Ctrl+F)"],
  ["Review", "Saved filters…", "the Albums tab: saved searches are smart albums now"],
  ["Review", "Edit", "right-click a photo, the selection bar, or E"],
  ["Review", "Underwater fix", "right-click a photo, the selection bar, or U"],
  ["Review", "Compare side by side", "right-click a photo, the selection bar, or C"],
  ["Review", "Set owner…", "right-click a photo › Set owner…"],
  ["Review", "Map", "the sidebar's Map, or M"],
  ["Review", "Delete marked photos…", "Trash: right-click a photo, the selection bar, Del or Ctrl+Del"],
  ["Review", "Delete vault", "Trash: the sidebar's Review › Trash › Delete vault"],
  ["Albums", "Album editor…", "the Albums tab"],
  ["Albums", "New album…", "the Albums tab's New album and New smart album"],
  ["Albums", "Add to album…", "right-click a photo, the selection bar, or A"],
  ["Albums", "Save as album…", "the filter bar's Save as smart album"],
  ["Albums", "Export to a photo frame…", "the Albums tab's Export to a photo frame…, or an album's Set up export…"],
  ["Albums", "Export…", "right-click a photo › Export…"],
  ["Albums", "Checked-out photos", "the Import tab › Checked-out photos"],
  ["Settings", "(each page)", "the Settings gear, then the page on the left (Ctrl+, for Appearance)"],
  ["Settings", "People…", "the Settings gear › People…"],
  ["Help", "Help", "the ? at the top right (F1)"],
  ["Help", "Keyboard shortcuts", "? on the keyboard, or Help › Keyboard shortcuts"],
  ["Help", "Copy or Move: your originals", "Help › Importing › Copy or Move: your originals"],
  ["Help", "Show log folder", "Help › Show log folder"],
];

export function PhotoReview() {
  const { notify, fail } = useNotices();
  const theme = useTheme();
  const [view, setView] = useState<View>(START_VIEW);
  const [tabs, setTabs] = useState<ViewerTab[]>([]);
  const [activeTab, setActiveTab] = useState<number | null>(null);
  const [selection, setSelection] = useState<Selection>(EMPTY_SELECTION);
  const [size, setSize] = useState<GridSize>(readSize);
  const [folded, setFolded] = useState<Set<string>>(new Set());
  const [large, setLarge] = useState<{ ids: number[]; start: number; back?: (last: number) => void } | null>(null);
  const [filterWindow, setFilterWindow] = useState(false);
  const [dialog, setDialog] = useState<null | "keys">(null);
  const [importView, setImportView] = useState<ImportView | null>(null);
  const [staged, setStaged] = useState<Staged>({});
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [mapScreen, setMapScreen] = useState<MapScreen | null>(null);
  const [exportOpen, setExportOpen] = useState(false); // L1 Album export
  const [sideToken, setSideToken] = useState(0);
  const [showDetails, setShowDetails] = useState(true);
  const side = useSidebarLayout(); // width (draggable divider), hidden or shown (Ctrl+B), both kept
  const { shown: showSidebar, setShown: setShowSidebar } = side;
  const [groupPicker, setGroupPicker] = useState(false);
  const [themePicker, setThemePicker] = useState(false);
  const [showMarks, setShowMarks] = useState(readShowMarks);
  const cols = useRef(4);

  const filter = useMemo(() => combineFilters(view.nodeFilter, view.barFilter), [view.nodeFilter, view.barFilter]);
  const data = useGridData(filter, view.groupBy, view.newestFirst);
  // Photos that leave the view (deleted, restored, removed, imported over) leave the selection too.
  useSelectionPrune(filter, data.loading, selection, setSelection, sideToken);
  /** After any change the grid, the sidebar's counts (Trash among them) and the Edited badges load again. */
  const changed = useCallback(() => {
    data.reload();
    setSideToken((t) => t + 1);
    editedStore.clear();
  }, [data]);
  const issueNav = useIssueNav(filter, ALL_ISSUES, view.newestFirst, selection.focus, sideToken, (id) =>
    setSelection({ ids: new Set([id]), anchor: id, focus: id }),
  );


  const refreshPhotos = useCallback(
    async (ids: number[]) => {
      if (ids.length > 60) {
        changed();
        return;
      }
      const details = await Promise.all(ids.map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null)));
      photoStore.put(details.filter((d): d is NonNullable<typeof d> => !!d).map((d) => d.summary));
      setSideToken((t) => t + 1);
      editedStore.clear();
    },
    [changed],
  );
  const marked = useCallback(() => setSideToken((t) => t + 1), []);
  const marks = useMarks(changed, marked);
  // L4 Similar photos: stacks, compare side by side, look-alikes (src/similar).
  const similar = useSimilar({ focusId: selection.focus, selectedIds: targetIds(selection), gridVersion: data.version, onChanged: changed, onOpenLarge: (ids, start) => setLarge({ ids, start }) });
  // C12/C16 Edit view and Underwater fix: keys E and U, right-click and the selection bar (src/edit).
  const editScreens = useEditScreens({ ids: targetIds(selection), focus: selection.focus, onChanged: changed });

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
      if (st.large || st.filterWindow || st.dialog || st.importView || isTyping(e.target) || topWindowOpen() || document.querySelector(".popover, .map-overlay, .ae-window")) return;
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
      else if (e.key === "r" || e.key === "R") {
        if (!ids.length) notify("Select a photo first, then press R to turn it.", "info");
        else void call("edits/update_orientation", { photo_ids: ids, quarter_turns: 1 }).then(() => refreshPhotos(ids), (err) => fail(err, "Rotate"));
      }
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

  // Other windows (Help pages, the sidebar, Settings) send commands as pyphoto:menu events; each opens its place.
  const commandsRef = useRef<Record<string, () => void>>({});
  useEffect(() => {
    const onCommand = (e: Event) => {
      const command = (e as CustomEvent<string>).detail;
      if (command === "file.utilities") return; // the Utilities screens listen for it themselves
      commandsRef.current[command]?.();
    };
    window.addEventListener("pyphoto:menu", onCommand);
    return () => window.removeEventListener("pyphoto:menu", onCommand);
  }, []);

  /** The Photos tab: close whatever covers the grid and go back to it. */
  const showGrid = useCallback(() => {
    setImportView(null);
    setMapScreen(null);
    setDialog(null);
    setFilterWindow(false);
    setExportOpen(false);
    setGroupPicker(false);
  }, []);

  // --- the places and their screens -----------------------------------------------------
  // L5 export and check-out: right-click › Export…, and the Import tab's Checked-out photos (src/export).
  const exportScreens = useExportScreens(targetIds(selection));
  // L2 Utilities window: the Utilities tab, and the scheduler notice at start (src/utilities).
  const utilitiesScreens = useUtilitiesScreens(targetIds(selection), () => setImportView("history"), (id) => setLarge({ ids: [id], start: id }));
  // L9 Migration: the Import tab's "Move over from PyPhotoOrganizer 2.x…" (src/migration).
  const migrationScreen = useMigrationScreen();
  // CC-004 People: the Settings gear's People… and right-click › Set owner… (src/people).
  const peopleScreens = usePeopleScreens(targetIds(selection), changed);
  // The Settings window: the gear, Ctrl+, and links from other windows (src/settings).
  const settingsScreens = useSettingsScreens(theme, { on: showMarks, set: setShowMarks }, peopleScreens.openPeople);
  // C9 Albums (D-44): the Albums tab, Add to album… (A) and the filter bar's Save as smart album (src/albums).
  const albumScreens = useAlbumScreens({
    selectedIds: targetIds(selection),
    filter,
    title: view.title,
    onChanged: changed,
    onOpenLarge: (ids, start) => setLarge({ ids, start }),
    onShowInPhotos: (f, title) => {
      setView((v) => ({ ...v, title, nodeRef: null, nodeFilter: null, barFilter: f, activeKey: null }));
      setSelection(EMPTY_SELECTION);
    },
    tabTools: (
      <button className="btn ghost" onClick={() => setExportOpen(true)}>
        <Upload size={14} aria-hidden="true" /> Export to a photo frame…
      </button>
    ),
  });
  const deleteScreens = useDeleteScreens({ onChanged: changed });
  // C11/C4 Needs review, Duplicates and Duplicate rules… (src/review).
  const reviewScreens = useReviewScreens({ onChanged: changed, onOpenLarge: (ids, start) => setLarge({ ids, start }), onOpenSimilar: similar.openList, onLocationReview: () => setMapScreen("review"), sidebarShown: showSidebar });
  // Help: the ? at the top right, F1 in any window (src/help).
  const help = useHelp();

  const rotate = (ids: number[]) => {
    if (!ids.length) notify("Select a photo first, then press R to turn it.", "info");
    else void call("edits/update_orientation", { photo_ids: ids, quarter_turns: 1 }).then(() => refreshPhotos(ids), (err) => fail(err, "Rotate"));
  };

  // The top bar: each tab goes to one place, closing whatever else covers the grid.
  const place: Place = importView ? "import" : utilitiesScreens.shown ? "utilities" : albumScreens.tabOpen ? "albums" : "photos";
  const goTo = (p: Place) => {
    showGrid();
    reviewScreens.close();
    if (p !== "albums") albumScreens.close();
    if (p !== "utilities") utilitiesScreens.close();
    if (p === "albums") albumScreens.openTab();
    else if (p === "import") setImportView("start");
    else if (p === "utilities") utilitiesScreens.open();
  };

  commandsRef.current = {
    "view.grid": () => goTo("photos"),
    "albums.editor": () => goTo("albums"),
    "file.import": () => goTo("import"),
    "file.waiting-for-approval": () => { goTo("import"); setImportView("waiting"); },
    "file.import-history": () => { goTo("import"); setImportView("history"); },
    "file.migrate": () => { goTo("import"); migrationScreen.open(); },
    "export.checkouts": () => { goTo("import"); exportScreens.openCheckOuts(); },
    "file.utilities": () => goTo("utilities"),
    "file.settings": () => settingsScreens.open(),
    "settings.disks": () => settingsScreens.open("disks"),
    "settings.holidays": () => settingsScreens.open("holidays"),
    "settings.people": peopleScreens.openPeople,
    "help.open": () => help.open(),
    "filter.window": () => setFilterWindow(true),
    "filters.saved": () => goTo("albums"),
    "view.map": () => setMapScreen("map"),
    "actions.needs-review": reviewScreens.openNeedsReview,
    "actions.duplicates": reviewScreens.openDuplicates,
    "review.similar": similar.openList,
    "review.location": () => setMapScreen("review"),
    "file.delete-vault": deleteScreens.openVault,
    "albums.new": () => { goTo("photos"); albumScreens.openTab({ kind: "new", smart: false }); },
    "albums.add": albumScreens.addToAlbum,
    "review.edit": editScreens.openEdit,
    "review.underwater": editScreens.openUnderwater,
    "review.compare": similar.compare,
    "review.delete": () => deleteScreens.openDeleteMarked(),
  };

  // --- render -----------------------------------------------------------------------------
  const selectedIds = [...selection.ids];
  const shown = data.total;
  const ctxIds = targetIds(selection);

  return (
    <div className={`app${showSidebar ? "" : " no-sidebar"}${showDetails ? "" : " no-details"}`} style={side.style}>
      <TopBar
        active={place}
        onPlace={goTo}
        onSettings={() => settingsScreens.open()}
        onHelp={() => help.open()}
        onSearch={search}
      />
      {showSidebar && (
        <Sidebar
          activeKey={reviewScreens.activeKey ?? view.activeKey}
          onPick={(p, inNewTab) => reviewScreens.pickFromSidebar(p) || void onPick(p, inNewTab)}
          refreshToken={sideToken}
        />
      )}
      {side.divider}
      <main className="centre">
        <TabsBar tabs={tabs} active={activeTab} onSelect={(id) => void switchTab(id)} onClose={(id) => void closeTab(id)} onNew={() => void newTab()} />
        <FilterBar
          filter={view.barFilter}
          onChange={(f) => {
            setView((v) => ({ ...v, barFilter: f }));
            setSelection(EMPTY_SELECTION);
          }}
          onOpenWindow={() => setFilterWindow(true)}
          saveAs={albumScreens.saveAs}
        />
        <div className="grid-head">
          <strong className="grid-title">{view.title}</strong>
          <span className="muted">{shown === null ? "" : `${shown.toLocaleString()} photo${shown === 1 ? "" : "s"}`}</span>
          <span className="spacer" />
          <div className="view-bar" role="toolbar" aria-label="View">
            <ViewPicker
              open={groupPicker}
              onOpen={setGroupPicker}
              groupBy={view.groupBy}
              newestFirst={view.newestFirst}
              subAlbums={subAlbumsOf(view.barFilter)}
              showMarks={showMarks}
              onGroupBy={(g) => setView((v) => ({ ...v, groupBy: g }))}
              onNewestFirst={(n) => setView((v) => ({ ...v, newestFirst: n }))}
              onSubAlbums={(on) => setView((v) => (v.barFilter ? { ...v, barFilter: withSubAlbums(v.barFilter, on) } : v))}
              onShowMarks={setShowMarks}
              onSay={(t) => notify(t)}
            />
            <div className="seg sizes" role="group" aria-label="Thumbnail size">
              {GRID_SIZES.map((s) => (
                <button key={s} className={size === s ? "on" : ""} aria-pressed={size === s} aria-label={`${s} thumbnails`} title={`${s} thumbnails`} onClick={() => changeSize(s)}>
                  <span className={`size-icon s-${s}`} />
                </button>
              ))}
            </div>
            <button className={`btn ghost${showSidebar ? " on" : ""}`} aria-label="Show or hide the sidebar" title="Show or hide the sidebar (Ctrl+B)" aria-pressed={showSidebar} onClick={() => setShowSidebar((s) => !s)}>
              <PanelLeft size={15} aria-hidden="true" />
            </button>
            <button className={`btn ghost${showDetails ? " on" : ""}`} aria-label="Show or hide the details" aria-pressed={showDetails} onClick={() => setShowDetails((s) => !s)}>
              <PanelRight size={15} aria-hidden="true" />
            </button>
            <div className="shortcut-wrap">
              <button className="btn ghost" aria-expanded={themePicker} aria-label="Theme" title="Theme: Match the system, Dark or Light" onClick={() => setThemePicker((t) => !t)}>
                <SunMoon size={15} aria-hidden="true" />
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
                          <span className="menu-check">{theme.choice === choice ? <Check size={13} aria-hidden="true" /> : null}</span>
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
        {view.nodeRef === "library:recent" && (data.total ?? 0) > 0 && <JustImportedBanner />}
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
            showMarks={showMarks}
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
            emptyState={
              <GridEmpty
                filtered={!!view.barFilter}
                narrowed={!!view.nodeRef && view.nodeRef !== "library:all"}
                title={view.title}
                justImported={view.nodeRef === "library:recent"}
                onDisks={() => settingsScreens.open("disks")}
                onImport={() => setImportView("start")}
                onHelp={() => help.open("getting-started")}
                onClearFilter={() => setView((v) => ({ ...v, barFilter: null }))}
                onAllPhotos={() => void onPick({ kind: "node", ref: "library:all", label: "All photos" }, false)}
              />
            }
          />
        </div>
        {selection.ids.size >= 2 && (
          <SelectionBar
            ids={selectedIds}
            staged={staged}
            extra={editScreens.selectionButton}
            onFavourite={() => void marks.toggleFavourite(selectedIds)}
            onRedX={() => void marks.toggleRedX(selectedIds)}
            onAddToAlbum={albumScreens.addToAlbum}
            onEdit={editScreens.openEdit}
            onCompare={similar.compare}
            onDeleteMarked={() => deleteScreens.openDeleteMarked(selectedIds)}
            onMore={(x, y) => setMenu({ x, y })}
            onDeselect={() => setSelection(EMPTY_SELECTION)}
            onCancelStaged={() => setStaged({})}
            onApply={() => void applyStaged()}
            onChanged={(ids) => void refreshPhotos(ids)}
          />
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
          issueNav={issueNav}
        />
      )}
      {large && (
        <LargeView
          ids={large.ids}
          startId={large.start}
          marks={marks}
          onChanged={(ids) => void refreshPhotos(ids)}
          onDelete={(id) => deleteScreens.openDeleteMarked([id])}
          onClose={(last) => {
            setLarge(null);
            if (large.back) return large.back(last); // opened from the map: back to the map as it was
            setSelection((s) => (s.ids.size > 1 ? { ...s, focus: last } : { ids: new Set([last]), anchor: last, focus: last }));
          }}
        />
      )}
      {filterWindow && (
        <FilterWindow
          initial={view.barFilter}
          base={view.nodeFilter}
          onClose={() => setFilterWindow(false)}
          onMade={() => setSideToken((t) => t + 1)}
          onShow={(f) => {
            setView((v) => ({ ...v, barFilter: f }));
            setSelection(EMPTY_SELECTION);
            setFilterWindow(false);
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
          onOpenMigration={migrationScreen.open}
          onOpenCheckOuts={exportScreens.openCheckOuts}
        />
      )}
      {menu && (
        <PhotoMenu
          x={menu.x}
          y={menu.y}
          count={ctxIds.length}
          photoId={ctxIds.length === 1 ? ctxIds[0] : null}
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
            edit: editScreens.openEdit,
            underwater: editScreens.openUnderwater,
            compare: similar.compare,
            rotate: () => rotate(ctxIds),
            setOwner: peopleScreens.setOwner,
            exportPhotos: exportScreens.exportPhotos,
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
            onOpenPhotos={(ids, start, back) => setLarge({ ids, start: ids[start], back })}
            size={size}
            showMarks={showMarks}
            marks={marks}
            onDeleteMarked={(ids) => deleteScreens.openDeleteMarked(ids)}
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

