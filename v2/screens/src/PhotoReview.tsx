/**
 * Photo Review (Spec 7): the top bar on top (tabs to one place each, no drop-down menus); sidebar on the left; tabs, filter bar, view buttons and grid in the
 * middle; the details panel on the right (what you have chosen goes on the right).
 * Each tab keeps its sidebar node, filter bar, grouping, order and selection (filters viewer tabs).
 */
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiCallError, call } from "./api/client";
import { combineFilters, isEmptyFilter, makeFilter } from "./api/filters";
import { Check, PanelLeft, PanelRight, SquareMinus, SunMoon, Upload } from "lucide-react";
import { ViewPicker, subAlbumsOf, withSubAlbums } from "./components/ViewPicker";
import { useIssueNav } from "./state/useIssueNav";
import { groupPhotoIds } from "./state/groupIds";
import type { AlbumDetail, Filter, GroupLevel, SearchSuggestion, ViewerTab } from "./api/types";
import { DetailsPanel, useQuickEdits } from "./components/DetailsPanel";
import { useToolBarKey } from "./components/ToolBar";
import { KeysHelp, TabsBar } from "./components/Dialogs";
import { type GridExtra, ALL_ISSUES, usePhotoGridControls, type PhotoActions } from "./components/usePhotoGridControls";
import { FilterBar } from "./components/FilterBar";
import { useJobWatch, useLibraryChanges, type Topic } from "./state/changes";
import { FilterWindow } from "./components/FilterWindow";
import { LargeView } from "./components/LargeView";
import { ImportWindow, type ImportView } from "./import/ImportWindow";
import { InterruptedImport } from "./import/InterruptedImport";
import { TopBar, type Place } from "./components/TopBar";
import { Popover } from "./components/Popover";
import { GridEmpty } from "./components/GridEmpty";
import { InReviewNote } from "./components/InReviewNote";
import { VersionCopyNote } from "./components/VersionCopyNote";
import { PhotoGrid } from "./components/PhotoGrid";
import { photoDragProps } from "./albums/FolderTree";
import { Sidebar, pickKey, type Pick } from "./components/Sidebar";
import { useSidebarLayout } from "./components/useSidebarLayout";
import { useDetailsWidth } from "./components/useDetailsWidth";
import { NoticeArea, useNotices } from "./state/notices";
import { photoStore } from "./state/photoStore";
import { useSelectionPrune } from "./state/useSelectionPrune";
import { checkedOutStore, editedStore } from "./components/Thumb";
import { EMPTY_SELECTION, selectMany, targetIds, type Selection } from "./state/selection";
import { sortFor, useGridData, type GridGroup } from "./state/useGridData";
import { useMarks } from "./state/useMarks";
import { useAsk } from "./state/useAsk";
import { useTheme } from "./theme/useTheme";
import { useExportScreens } from "./export/useExportScreens";
import type { MapScreen } from "./map/MapWindow";
import { useSimilar } from "./similar/useSimilar";
import { useEditScreens } from "./edit/useEditScreens";
import { useUtilitiesScreens } from "./utilities/useUtilitiesScreens";
import { useMigrationScreen } from "./migration/useMigrationScreen";
import { usePeopleScreens } from "./people/usePeopleScreens";
import { useSettingsScreens } from "./settings/useSettingsScreens";
import { MARKS_CHOICE, readShowMarks } from "./settings/appearance";
import { useChoiceElsewhere } from "./state/choices";
import { useGroupFolds } from "./state/useGroupFolds";
import { GroupFoldButtons } from "./components/GroupFoldButtons";
import { canTakeOut, takeOutOfAlbum } from "./albums/takeOut";
import { useAlbumScreens } from "./albums/useAlbumScreens";
import { useDeleteScreens } from "./delete/useDeleteScreens";
import { useReviewScreens } from "./review/useReviewScreens";
import { useHelp } from "./help/useHelp";
import { BackupReminder } from "./settings/BackupReminder";
import { BackupWhereAtStart } from "./settings/BackupWhere";
import { LibraryReady } from "./components/LibraryReady";
import { JustImportedBanner } from "./import/JustImportedNote";
import { frontWindow, printKeyTaken, windowOver } from "./state/keyScope";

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

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

/**
 * The commands other windows send as pyphoto:menu events (Help pages' "Open …" buttons, the
 * sidebar's Review lines, Settings, Utilities), each with the one place in the app it opens.
 * There are no menus: the top bar's tabs go to one place each, and every other action lives where
 * it is used (right-click on a photo, the sidebar, the keys).
 */
/** The sidebar's Review › Similar photos line, marked while Similar photos is shown. */
const SIMILAR_LINE = "review:similar";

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
  "settings.backup": "the Settings gear › Backup",
  "settings.people": "the Settings gear › Owners…",
  "help.open": "the ? (Help) at the top right",
  "filter.window": "the filter bar's Filter button (Ctrl+F)",
  "filters.saved": "the Albums tab: saved searches are smart albums now",
  "view.map": "the key (M): the photos shown now on the map",
  "view.map.all": "the sidebar's Map: every photo with a position",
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
  ["Import", "Utilities…", "the Utilities tab (Ctrl+U)"],
  ["Import", "Migrate from 2.x…", "the Import tab › Move over from PyPhotoOrganizer 2.x…"],
  ["Review", "Photo grid", "the Photos tab (Ctrl+H)"],
  ["Review", "Large photo", "Space, double-click, or right-click a photo › Open large"],
  ["Review", "Needs review", "the sidebar's Review › Needs review"],
  ["Review", "Duplicates", "the sidebar's Review › Duplicates"],
  ["Review", "Duplicate rules…", "the Rules button inside Duplicates"],
  ["Review", "Similar photos", "the sidebar's Review › Similar photos"],
  ["Review", "Location review", "the sidebar's Review › Location review"],
  ["Review", "Filter window…", "the filter bar's Filter button (Ctrl+F)"],
  ["Review", "Saved filters…", "the Albums tab: saved searches are smart albums now"],
  ["Review", "Edit", "right-click a photo (one or several), or E"],
  ["Review", "Underwater fix", "right-click a photo (one or several), or U"],
  ["Review", "Compare side by side", "right-click a photo (one or several), or C"],
  ["Review", "Set owner…", "right-click a photo › Set owner…"],
  ["Review", "Map", "the sidebar's Map, or M"],
  ["Review", "Delete marked photos…", "Trash: right-click a photo (one or several), Del or Ctrl+Del"],
  ["Review", "Delete vault", "Trash: the sidebar's Review › Trash › Delete vault"],
  ["Albums", "Album editor…", "the Albums tab (Ctrl+L)"],
  ["Albums", "New album…", "the Albums tab's New album and New smart album"],
  ["Albums", "Add to album…", "right-click a photo (one or several), or A"],
  ["Albums", "Save as album…", "the filter bar's Save as smart album"],
  ["Albums", "Export to a photo frame…", "the Albums tab's Export to a photo frame…, or an album's Set up export…"],
  ["Albums", "Export…", "right-click a photo › Export…"],
  ["Albums", "Checked-out photos", "the Import tab › Checked-out photos"],
  ["Settings", "(each page)", "the Settings gear, then the page on the left (Ctrl+, for Appearance)"],
  ["Settings", "Owners…", "the Settings gear › Owners…"],
  ["Help", "Help", "the ? at the top right (F1)"],
  ["Help", "Keyboard shortcuts", "? on the keyboard, or Help › Keyboard shortcuts"],
  ["Help", "Copy or Move: your originals", "Help › Importing › Copy or Move: your originals"],
  ["Help", "Show log folder", "Help › Show log folder"],
];

/** The one album these photos are of (its sidebar line's rule, whatever else narrows it), or null. */
export function oneAlbumOf(f: Filter | null): number | null {
  const rules = (f?.root.items ?? []).flatMap((it) => (it.join === "and" && it.node.type === "rule" && it.node.kind === "in_album" && !it.node.negate ? [it.node] : []));
  return !f?.root.negate && rules.length === 1 && rules[0].album_ids?.length === 1 ? rules[0].album_ids[0] : null;
}

export function PhotoReview() {
  const { notify, fail } = useNotices();
  const theme = useTheme();
  const [view, setView] = useState<View>(START_VIEW);
  const [tabs, setTabs] = useState<ViewerTab[]>([]);
  const [activeTab, setActiveTab] = useState<number | null>(null);
  const [selection, setSelection] = useState<Selection>(EMPTY_SELECTION);
  /** D (Dates) with one photo: the details panel opens the date choice. */
  const datesAsk = useAsk(selection);
  /** Enter (Title, CC-073): the details panel puts the cursor in the Title field. */
  const titleAsk = useAsk(selection);
  const [large, setLarge] = useState<{ ids: number[]; start: number; back?: (last: number) => void } | null>(null);
  const [filterWindow, setFilterWindow] = useState(false);
  const [dialog, setDialog] = useState<null | "keys">(null);
  const [importView, setImportView] = useState<ImportView | null>(null);
  /** The selection of the album open in the Albums tab: the photo screens act on it while it is in front. */
  const [albumSel, setAlbumSel] = useState<Selection | null>(null);
  const [mapScreen, setMapScreen] = useState<MapScreen | null>(null);
  /** The sidebar's Map shows the whole library; M (View › Map) the photos shown now. */
  const [mapAll, setMapAll] = useState(false);
  const openMap = useCallback((all: boolean) => {
    setMapAll(all);
    setMapScreen("map");
  }, []);
  const [exportOpen, setExportOpen] = useState(false); // L1 Album export
  const [sideToken, setSideToken] = useState(0);
  const [showDetails, setShowDetails] = useState(true);
  useToolBarKey(); // the key that shows and hides the tool bar under the photos (CC-081)
  const detailsWidth = useDetailsWidth(showDetails); // the right panel's width: a divider like the sidebar's, kept
  const side = useSidebarLayout(); // width (draggable divider), hidden or shown (Ctrl+B), both kept
  const { shown: showSidebar, setShown: setShowSidebar } = side;
  const [groupPicker, setGroupPicker] = useState(false);
  const [themePicker, setThemePicker] = useState(false);
  const [showMarks, setShowMarks] = useState(readShowMarks);
  useChoiceElsewhere(MARKS_CHOICE, () => setShowMarks(readShowMarks()));
  /** The photo pressed in the grid: dragged onto a folder of a folder-tree album in the sidebar, it moves there (CC-067). */
  const pressed = useRef<number | null>(null);

  const filter = useMemo(() => combineFilters(view.nodeFilter, view.barFilter), [view.nodeFilter, view.barFilter]);
  const data = useGridData(filter, view.groupBy, view.newestFirst);
  // Going into an album (or any other line, tab or search) starts the groups as View › When opened says
  // (expanded unless collapsed was chosen; CC-071): folds last while you stay. Expand all / Collapse all above.
  const folds = useGroupFolds(data.groups, "photos", [view.activeKey, view.title, activeTab]);
  // Photos that leave the view (deleted, restored, removed, imported over) leave the selection too.
  // After a photo's own change (a date set) a selection that leaves the view moves on to the next photo;
  // after a delete or other change it empties.
  const moveOn = useRef(false);
  const gridOrder = data.order;
  const moveOnOrder = useCallback(() => (moveOn.current ? gridOrder() : null), [gridOrder]);
  useSelectionPrune(filter, data.loading, selection, setSelection, sideToken, false, moveOnOrder);
  /** Counts only: the photos shown stay as they are. */
  const marked = useCallback(() => {
    setSideToken((t) => t + 1);
    handled.current("marks");
  }, []);
  const handled = useRef<(...only: Topic[]) => void>(() => undefined);
  /** After any change the grid, the sidebar's counts (Trash among them) and the Edited badges load again. */
  const changed = useCallback(() => {
    moveOn.current = false;
    data.reload();
    setSideToken((t) => t + 1);
    editedStore.clear();
    checkedOutStore.clear();
    handled.current();
  }, [data]);
  // Anything changed anywhere (an approval, a job that ended, a setting, an undo): photos load again in place,
  // a mark or an album only the counts. What was just loaded again by `changed` is not loaded twice.
  useJobWatch(() => call("jobs/list_jobs", { page_size: 50 }));
  handled.current = useLibraryChanges(["photos", "marks", "albums", "storage"], (topics) => (topics.has("photos") ? changed() : marked()));
  const issueNav = useIssueNav(filter, ALL_ISSUES, view.newestFirst, selection.focus, sideToken, (id) =>
    setSelection({ ids: new Set([id]), anchor: id, focus: id }),
  );


  /** Photos changed (a date set, a turn): their cells show it at once, and the grid loads again so a photo
   * that no longer belongs (a date set in Needs a date) leaves it; the selection moves on to the next photo. */
  const refreshPhotos = useCallback(
    async (ids: number[]) => {
      if (ids.length <= 60) {
        const details = await Promise.all(ids.map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null)));
        photoStore.put(details.filter((d): d is NonNullable<typeof d> => !!d).map((d) => d.summary));
      }
      changed();
      moveOn.current = true;
    },
    [changed],
  );
  const quickEdit = useQuickEdits(refreshPhotos);
  const marks = useMarks(changed, marked);
  // L4 Similar photos: stacks, compare side by side, look-alikes (src/similar).
  const act = albumSel ?? selection;
  const similar = useSimilar({ focusId: act.focus, selectedIds: targetIds(act), gridVersion: data.version, onChanged: changed, onOpenLarge: (ids, start) => setLarge({ ids, start }) });
  // C12/C16 Edit view and Underwater fix: keys E and U and right-click (src/edit).
  // Closing them goes back to the photo last shown, focused and in view (an album's grid gives its own way back).
  const editScreens = useEditScreens({ ids: targetIds(act), focus: act.focus, onChanged: changed, onReturn: (last) => !albumSel && setSelection((s) => (s.ids.size > 1 ? { ...s, focus: last } : { ids: new Set([last]), anchor: last, focus: last })) });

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
        next = { ...view, title: p.label, nodeRef: null, nodeFilter: null, barFilter: { ...makeFilter([p.rule]), include_in_review: !!p.inReview }, activeKey: pickKey(p) };
      }
      if (inNewTab) await newTab(next);
      else {
        setView(next);
        setSelection(EMPTY_SELECTION);
      }
    },
    [view, newTab, fail],
  );

  // --- selection --------------------------------------------------------------------------
  const order = data.order;
  const onSelectGroup = useCallback(
    async (g: GridGroup, on: boolean) => {
      try {
        const ids = await groupPhotoIds(filter, view.groupBy, g.keys);
        setSelection((s) => {
          if (on) return selectMany(ids, s);
          const left = new Set(s.ids);
          ids.forEach((i) => left.delete(i));
          return { ...s, ids: left, every: false };
        });
      } catch (e) {
        fail(e, "Selecting the group");
      }
    },
    [filter, view.groupBy, fail],
  );

  // A suggestion picked under the search field (CC-064): its own rule, or the saved filter it names.
  const pickSuggestion = useCallback(
    async (s: SearchSuggestion) => {
      try {
        const f = s.rule ? makeFilter([s.rule]) : (await call("filters/get_saved_filter", { filter_id: s.filter_id as number })).filter;
        setView((v) => ({ ...v, title: s.label, nodeRef: null, nodeFilter: null, barFilter: f, activeKey: null }));
        setSelection(EMPTY_SELECTION);
      } catch (e) {
        fail(e, "Search");
      }
    },
    [fail],
  );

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
  const exportScreens = useExportScreens(targetIds(act));
  // L2 Utilities window: the Utilities tab, and the scheduler notice at start (src/utilities).
  const utilitiesScreens = useUtilitiesScreens(targetIds(selection), () => setImportView("history"), (id) => setLarge({ ids: [id], start: id }));
  // L9 Migration: the Import tab's "Move over from PyPhotoOrganizer 2.x…" (src/migration).
  const migrationScreen = useMigrationScreen();
  // CC-004 Owners (named People until CC-102): the Settings gear's Owners… and right-click › Set owner… (src/people).
  const peopleScreens = usePeopleScreens(targetIds(act), changed);
  // The Settings window: the gear, Ctrl+, and links from other windows (src/settings).
  const settingsScreens = useSettingsScreens(theme, { on: showMarks, set: setShowMarks }, peopleScreens.openPeople);
  // C9 Albums (D-44): the Albums tab, Add to album… (A) and the filter bar's Save as smart album (src/albums).
  // The photo screens for the grid in front: the Photos grid, or an album's photos in the Albums tab.
  const photoActions: PhotoActions = {
    marks,
    showMarks,
    addToAlbum: () => albumScreens.addToAlbum(),
    openEdit: editScreens.openEdit,
    openUnderwater: editScreens.openUnderwater,
    compare: similar.compare,
    deleteMarked: (ids) => deleteScreens.openDeleteMarked(ids),
    setOwner: peopleScreens.setOwner,
    exportPhotos: exportScreens.exportPhotos,
    rotate: (ids) => void quickEdit("Rotate", ids), // R, right-click and the tool bar: one way, with its Undo step
    notBuilt,
    refresh: (ids) => void refreshPhotos(ids),
    // D with one photo: the details panel (shown if it was hidden) opens its date choice
    askDates: () => {
      setShowDetails(true);
      datesAsk.ask();
    },
    // Enter: the details panel (shown if it was hidden) puts the cursor in the Title (CC-073)
    askTitle: () => {
      setShowDetails(true);
      titleAsk.ask();
    },
  };
  const albumScreens = useAlbumScreens({
    selectedIds: targetIds(act),
    actions: photoActions,
    refreshToken: sideToken,
    onSelection: setAlbumSel,
    filter,
    title: view.title,
    onChanged: changed,
    onOpenLarge: (ids, start, back) => setLarge({ ids, start, back }),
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

  // The Issues box's Move to Trash (a damaged file, CC-103): Trash at Marked to delete, offering those photos.
  const openDeleteRef = useRef(deleteScreens.openDeleteMarked);
  openDeleteRef.current = deleteScreens.openDeleteMarked;
  useEffect(() => {
    const onTrash = (e: Event) => openDeleteRef.current((e as CustomEvent<number[]>).detail ?? []);
    window.addEventListener("pyphoto:trash", onTrash);
    return () => window.removeEventListener("pyphoto:trash", onTrash);
  }, []);
  // C11/C4 Needs review, Duplicates and Duplicate rules… (src/review).
  const reviewScreens = useReviewScreens({ refreshToken: sideToken, onChanged: changed, onOpenLarge: (ids, start) => setLarge({ ids, start }), onOpenSimilar: similar.openList, onLocationReview: () => setMapScreen("review"), sidebarShown: showSidebar });
  // Help: the ? at the top right, F1 in any window (src/help).
  const help = useHelp();

  // An album opened from the sidebar: right-click takes photos out of it, as on the Albums tab.
  const openAlbumId = oneAlbumOf(view.barFilter);
  const [openAlbum, setOpenAlbum] = useState<AlbumDetail | null>(null);
  useEffect(() => {
    setOpenAlbum(null);
    if (openAlbumId === null) return;
    let live = true;
    call("albums/get_album", { album_id: openAlbumId })
      .then((a) => live && setOpenAlbum(a))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [openAlbumId]);
  const albumExtras: GridExtra[] = canTakeOut(openAlbum)
    ? [{
        label: "Remove from album",
        icon: <SquareMinus size={14} aria-hidden="true" />,
        run: () => void takeOutOfAlbum(openAlbum!, targetIds(selection), notify, fail, changed).then((ok) => ok && setSelection(EMPTY_SELECTION)),
      }]
    : [];

  // The grid's controls (right-click, sizes, keys), shared with an album's photos.
  const grid = usePhotoGridControls({
    extras: albumExtras,
    actions: photoActions,
    selection,
    setSelection,
    order,
    openLargeIds: (ids, start) => setLarge({ ids, start }),
    filter,
    sort: sortFor(view.newestFirst),
  });
  const { size, openLarge, nextIssue } = grid;

  // --- keys -------------------------------------------------------------------------------
  const keyState = useRef({ large, filterWindow, dialog, importView, utilities: utilitiesScreens.shown, albumTab: albumScreens.tabOpen });
  keyState.current = { large, filterWindow, dialog, importView, utilities: utilitiesScreens.shown, albumTab: albumScreens.tabOpen };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const st = keyState.current;
      if (st.large || st.filterWindow || st.dialog || st.importView || st.utilities || isTyping(e.target) || windowOver(null)) return;
      const ctrl = e.ctrlKey || e.metaKey;
      let handled = true;
      if (ctrl && (e.key === "f" || e.key === "F")) setFilterWindow(true);
      else if (ctrl && (e.key === "k" || e.key === "K")) document.getElementById("search-box")?.focus();
      else if (st.albumTab) return; // the Albums tab's grid has its own keys: none reach the Photos grid behind it
      else if (!ctrl && e.key === "?") setDialog("keys");
      else if (!ctrl && (e.key === "m" || e.key === "M")) openMap(false);
      else handled = grid.handleKey(e);
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [grid.handleKey]);

  // The tabs' keys (CC-073), from any tab: Ctrl+H Photos ("Home"), Ctrl+L Albums, Ctrl+I Import, Ctrl+U Utilities.
  // Not while typing, while a window over the screen has the keyboard, or in the large view, editor or compare.
  // Ctrl+P (Print) is the grids' own; anywhere else it says where to print from.
  const goToRef = useRef<(p: Place) => void>(() => undefined);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.defaultPrevented) return;
      if (isTyping(e.target) || keyState.current.large || document.querySelector(".popover")) return;
      // The map, Export to a photo frame and the review lists close on the way to a tab; any other window keeps the key.
      const front = frontWindow();
      if (front && !front.matches(".map-overlay, .map-window, .ae-window, .rv-pane")) return;
      const k = e.key.toLowerCase();
      const to: Place | null = k === "h" ? "photos" : k === "l" ? "albums" : k === "i" ? "import" : k === "u" ? "utilities" : null;
      if (to && e.shiftKey) return; // Ctrl+Shift+I is no longer Import (CC-073): the plain Ctrl keys only
      if (to) {
        e.preventDefault();
        goToRef.current(to);
      } else if (k === "p" && !e.shiftKey) {
        // Said only when no grid, strip or large view took Ctrl+P (they may hear the key after this listener):
        // the Import and Utilities tabs, the album wall, nothing chosen. The browser's own print never opens.
        e.preventDefault();
        const ev = e;
        setTimeout(() => {
          if (!printKeyTaken(ev)) notify("Choose photos in Photos or in an album first, then press Ctrl+P to print them.");
        }, 0);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [notify]);


  // The top bar: each tab goes to one place, closing whatever else covers the grid.
  const place: Place = importView ? "import" : utilitiesScreens.shown ? "utilities" : albumScreens.tabOpen ? "albums" : "photos";
  const goTo = (p: Place) => {
    showGrid();
    reviewScreens.close();
    similar.closeList();
    if (p !== "albums") albumScreens.close();
    if (p !== "utilities") utilitiesScreens.close();
    if (p === "albums") albumScreens.openTab();
    else if (p === "import") setImportView("start");
    else if (p === "utilities") utilitiesScreens.open();
  };

  goToRef.current = goTo;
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
    "settings.backup": () => settingsScreens.open("backup"),
    "settings.people": peopleScreens.openPeople,
    "help.open": () => help.open(),
    "filter.window": () => setFilterWindow(true),
    "filters.saved": () => goTo("albums"),
    "view.map": () => openMap(false),
    "view.map.all": () => openMap(true),
    "actions.needs-review": () => { similar.closeList(); reviewScreens.openNeedsReview(); },
    "actions.duplicates": () => { similar.closeList(); reviewScreens.openDuplicates(); },
    "review.similar": () => { reviewScreens.close(); similar.openList(); },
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

  return (
    <div className={`app${showSidebar ? "" : " no-sidebar"}${showDetails ? "" : " no-details"}`} style={{ ...side.style, ...detailsWidth.style }}>
      <TopBar
        active={place}
        onPlace={goTo}
        onSettings={() => settingsScreens.open()}
        onHelp={() => help.open()}
        onSearch={search}
        onPick={(s) => void pickSuggestion(s)}
      />
      {showSidebar && (
        <Sidebar
          activeKey={similar.listOpen ? SIMILAR_LINE : (reviewScreens.activeKey ?? view.activeKey)}
          onPick={(p, inNewTab) => {
            similar.closeList(); // another line goes back to the photos (or to Needs review's list)
            if (!reviewScreens.pickFromSidebar(p)) void onPick(p, inNewTab);
          }}
          refreshToken={sideToken}
          onChanged={changed}
        />
      )}
      {side.divider}
      {detailsWidth.divider}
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
        <BackupReminder />
        <BackupWhereAtStart />
        <div className="grid-head">
          <strong className="grid-title">{view.title}</strong>
          <span className="muted">{shown === null ? "" : `${shown.toLocaleString()} photo${shown === 1 ? "" : "s"}`}</span>
          <InReviewNote
            filter={filter}
            onShow={() => setView((v) => ({ ...v, barFilter: { ...(v.barFilter ?? makeFilter()), include_in_review: true } }))}
          />
          <span className="spacer" />
          {view.groupBy.length > 0 && <GroupFoldButtons folds={folds} />}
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
              groupsOpen={folds.choice}
              onGroupsOpen={folds.setChoice}
              onSay={(t) => notify(t)}
            />
            {grid.sizeButtons}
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
        <VersionCopyNote />
        <LibraryReady
          onShowPhotos={(f, title) => {
            setView((v) => ({ ...v, title, nodeRef: null, nodeFilter: null, barFilter: f, activeKey: null }));
            setSelection(EMPTY_SELECTION);
          }}
        />
        {view.nodeRef === "library:recent" && (data.total ?? 0) > 0 && <JustImportedBanner />}
        <div className="grid-area" {...photoDragProps(selection, pressed)} {...grid.areaProps}>
          {data.error instanceof ApiCallError && <div className="grid-error">{data.error.plain}</div>}
          <PhotoGrid
            data={data}
            selection={selection}
            folded={folds.folded}
            grouped={view.groupBy.length > 0}
            draggablePhotos
            {...grid.gridProps}
            onOpen={(id) => openLarge(id)}
            onFold={folds.toggle}
            onSelectGroup={(g, on) => void onSelectGroup(g, on)}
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
        {grid.toolBar}
      </main>
      {showDetails && (
        <DetailsPanel
          ids={selectedIds}
          focus={selection.focus}
          marks={marks}
          onOpenLarge={(id) => openLarge(id)}
          onNextIssue={() => void nextIssue()}
          onChanged={(ids) => void refreshPhotos(ids)}
          issueNav={issueNav}
          datesAsk={datesAsk}
          titleAsk={titleAsk}
        />
      )}
      {large && (
        <LargeView
          ids={large.ids}
          startId={large.start}
          marks={marks}
          onChanged={(ids) => void refreshPhotos(ids)}
          onDelete={(id) => deleteScreens.openDeleteMarked([id])}
          onFileInfo={(id) => grid.openFileInfo([id])}
          onPrint={(id) => grid.openPrint([id])}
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
      {grid.menu}
      {mapScreen && (
        <Suspense fallback={<div className="map-overlay" />}>
          <MapWindow
            start={mapScreen}
            query={mapAll || !filter || (isEmptyFilter(filter) && filter.include_in_review) ? null : (filter as unknown as Record<string, unknown>)}
            scopeTitle={view.title}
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

