/**
 * The album tree editor (Albums › Album editor…; Spec 7, Album tree editor; boards AlbumTree,
 * AlbumChanges, AlbumNew, AlbumHandPicked, AlbumGrouped, AlbumExport). The tree on the left (with a
 * grouped filter album's generated sub-albums in italics), the chosen album's settings in the middle
 * (grouping levels, suggestions, export), its photos on the right (with the suggestions strip and
 * Find photos to add for hand-picked albums), and the changes waiting at the bottom. Every change to the tree is kept in a
 * draft (albums.add_album_draft_change) until Write (Ctrl+S); Discard throws the draft away, and an
 * unwritten draft is reopened next time. Protect and Pin act at once, as their own calls do.
 *
 * Rules shown before the engine is asked: a protected album cannot be deleted or moved out of;
 * nothing hand-picked goes inside a filter album; an album cannot go inside itself. The engine
 * checks every rule again and the changes list shows any it refuses.
 * Keys: arrows move through the tree (left and right fold), Ctrl+S writes, Ctrl+Z undoes, Delete
 * deletes the album, Space opens the clicked photo large, Esc closes.
 */
import { ChevronDown, ChevronRight, FolderPlus, Images, Lock, PanelTop, Pin, Plus, Trash2, Upload, X } from "lucide-react";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiCallError, call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { AlbumDraft, DraftChange, Filter, DraftPreview, GeneratedAlbum, GroupLevel, Membership, NewDraftChange, PhotoSummary, SavedFilterInfo, Scope } from "../api/types";
import { PhotoCell } from "../components/PhotoCell";
import { useNotices } from "../state/notices";
import { AlbumFilterBuilder } from "./AlbumFilterBuilder";
import { SCOPE_WORDS, changeWords, levelWords } from "./changeWords";
import { ExportSection } from "./ExportSection";
import { GroupLevels, MAX_LEVELS } from "./GroupLevels";
import { AlbumIcon } from "./icons";
import { FindToAdd, Suggestions, ViewSwitch } from "./PhotoPicks";
import { loadSavedFilters, SavedFilterPicker, ScopeChoice, Switch, useSavedFilter } from "./parts";
import {
  MEMBERSHIP_WORDS,
  applyDraft,
  childrenOf,
  findNode,
  freeName,
  fromNode,
  isWithin,
  lineOf,
  loadAlbums,
  pathWords,
  photoWords,
  protectedBy,
  visibleRows,
  type EdNode,
} from "./tree";
import { BackToPhotos } from "../components/BackToPhotos";

/** A generated sub-album of a grouped filter album: its album and the group keys down to it. */
interface GenRef {
  albumId: number;
  keys: string[];
}
const genKey = (g: GenRef) => `gen:${g.albumId}:${JSON.stringify(g.keys)}`;
const ICON = 14;

interface Pending {
  ref: string;
  filterId: number | null;
  scope: Scope | null;
}

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

/** Saved filters built in the album editor for a draft: Discard deletes them (unless an album uses one). */
const madeKey = (draftId: string) => `pyphoto.albums.madeFilters.${draftId}`;
function madeFilters(draftId: string): { id: number; name: string }[] {
  try {
    const v = JSON.parse(localStorage.getItem(madeKey(draftId)) ?? "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}

export function AlbumEditor({ onClose, onChanged, onOpenLarge, reviewFilter = null, tools }: {
  onClose: () => void;
  /** Buttons Photo Review adds to the top line (Export to a photo frame…). */
  tools?: ReactNode;
  /** The filter applied in Photo Review when the editor opened, offered for a filter album. */
  reviewFilter?: Filter | null;
  /** The tree was written: the sidebar and grid show it. */
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number) => void;
}) {
  const { notify, fail } = useNotices();
  const [base, setBase] = useState<EdNode[] | null>(null);
  const [draft, setDraft] = useState<AlbumDraft | null>(null);
  const [preview, setPreview] = useState<DraftPreview | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [folded, setFolded] = useState<Set<string>>(new Set());
  const [pending, setPending] = useState<Pending | null>(null);
  const [nameText, setNameText] = useState("");
  const [photos, setPhotos] = useState<PhotoSummary[]>([]);
  const [focusPhoto, setFocusPhoto] = useState<number | null>(null);
  const [filters, setFilters] = useState<SavedFilterInfo[]>([]);
  /** The written suggestion filter of the chosen album (the tree list does not carry it). */
  const [suggestBase, setSuggestBase] = useState<{ ref: string; id: number | null } | null>(null);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [finding, setFinding] = useState(false);
  /** Generated sub-albums loaded so far, by their parent's key ("gen:..." or the album's ref). */
  const [gen, setGen] = useState<Map<string, GeneratedAlbum[]>>(new Map());
  const [genOpen, setGenOpen] = useState<Set<string>>(new Set());
  const [genSel, setGenSel] = useState<(GenRef & { label: string; count: number }) | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  /** The filter builder is open, starting from nothing (or the album's filter) or from Photo Review's filter. */
  const [building, setBuilding] = useState<null | { initial: Filter | null }>(null);
  /** Raised when the album's own saved filter is changed in place, so its counts and photos are asked again. */
  const [filterTick, setFilterTick] = useState(0);

  const reloadBase = useCallback(async () => {
    try {
      const list = await loadAlbums();
      // An album that only holds albums shows the photos of the albums inside it.
      const held = await Promise.all(
        list.map((a) => (a.membership === "none" ? call("albums/get_album", { album_id: a.album_id }).then((d) => d.photo_count_with_sub_albums, () => a.photo_count) : a.photo_count)),
      );
      setBase(list.map((a, i) => ({ ...fromNode(a, i), count: held[i] })));
    } catch (e) {
      fail(e, "Albums");
      setBase([]);
    }
  }, [fail]);

  const freshDraft = useCallback(async () => {
    try {
      setDraft(await call("albums/create_album_draft", {}));
    } catch (e) {
      fail(e, "Album draft");
    }
  }, [fail]);

  useEffect(() => {
    void reloadBase();
    (async () => {
      try {
        const open = await call("albums/list_album_drafts", { page_size: 1 });
        if (open.items.length) {
          setDraft(open.items[0]);
          if (open.items[0].changes.length) notify("Your unwritten album changes are back from last time. Write or Discard them below.");
        } else await freshDraft();
      } catch (e) {
        fail(e, "Album draft");
      }
    })();
  }, [reloadBase, freshDraft, notify, fail]);

  const nodes = useMemo(() => (base ? applyDraft(base, draft?.changes ?? []) : []), [base, draft]);
  const rows = useMemo(() => visibleRows(nodes, folded), [nodes, folded]);
  const node = findNode(nodes, selected);
  const parent = node ? findNode(nodes, node.parentRef) : undefined;
  const top = node ? lineOf(nodes, node.ref).at(-1) : undefined;
  const pend = pending && node && pending.ref === node.ref ? pending : null;
  const shownMembership: Membership | undefined = pend ? "filter" : node?.membership;
  const shownFilterId = pend ? pend.filterId : (node?.filterId ?? null);
  const shownScope = pend ? pend.scope : (node?.scope ?? null);
  const savedFilter = useSavedFilter(shownMembership === "filter" ? shownFilterId : null, filterTick);
  const changes = draft?.changes ?? [];

  useEffect(() => {
    if (!selected && rows.length) setSelected(rows[0].node.ref);
  }, [rows, selected]);
  useEffect(() => setNameText(node?.name ?? ""), [node?.ref, node?.name]);
  useEffect(() => {
    setFinding(false);
    setSuggestOpen(false);
  }, [node?.ref]);

  // Saved filter names, for the changes list, the suggestion filter and the photos heading.
  useEffect(() => {
    let live = true;
    loadSavedFilters(true)
      .then((l) => live && setFilters(l))
      .catch(() => live && setFilters([]));
    return () => {
      live = false;
    };
  }, [filterTick]);
  const filterName = useCallback((id: number) => filters.find((f) => f.filter_id === id)?.name ?? "a saved filter", [filters]);

  // The chosen album's written suggestion filter (hand-picked albums).
  const baseRef = node && !node.isNew && node.membership === "hand_picked" ? node.ref : null;
  useEffect(() => {
    let live = true;
    if (baseRef === null) return;
    call("albums/get_album", { album_id: Number(baseRef) })
      .then((a) => live && setSuggestBase({ ref: baseRef, id: a.suggest_filter_id }))
      .catch(() => live && setSuggestBase({ ref: baseRef, id: null }));
    return () => {
      live = false;
    };
  }, [baseRef]);
  const shownSuggest: number | null = node ? (node.suggestFilterId !== undefined ? node.suggestFilterId : suggestBase?.ref === node.ref ? suggestBase.id : null) : null;

  // Generated sub-albums of grouped filter albums, one level at a time as they are opened.
  const loadGen = useCallback(
    async (g: GenRef) => {
      const key = g.keys.length ? genKey(g) : String(g.albumId);
      try {
        const page = await call("albums/list_generated_sub_albums", { album_id: g.albumId, keys: g.keys.length ? g.keys : null, page_size: 500 });
        setGen((m) => new Map(m).set(key, page.items));
      } catch (e) {
        setGen((m) => new Map(m).set(key, []));
        fail(e, "Sub-albums");
      }
    },
    [fail],
  );
  const asked = useRef(new Set<string>());
  const grouped = (n: EdNode) => n.membership === "filter" && n.groupBy.length > 0 && !n.isNew && !n.changed && !n.deleted;
  useEffect(() => {
    for (const { node: n } of rows) if (grouped(n) && !folded.has(n.ref) && !asked.current.has(n.ref)) {
      asked.current.add(n.ref);
      void loadGen({ albumId: Number(n.ref), keys: [] });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, folded, loadGen]);
  useEffect(() => {
    asked.current = new Set();
    setGen(new Map());
  }, [base]);

  // A generated sub-album's photos: the album's photos in that group.
  useEffect(() => {
    let live = true;
    if (!genSel) return;
    const a = findNode(nodes, String(genSel.albumId));
    call("filters/list_photos", {
      filter: makeFilter([{ type: "rule", kind: "in_album", album_ids: [genSel.albumId], include_sub_albums: false }]),
      group_by: (a?.groupBy ?? []) as GroupLevel[],
      group_keys: genSel.keys,
      page_size: 50,
    })
      .then((p) => live && setPhotos(p.items))
      .catch((e) => live && fail(e, "Sub-album photos"));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [genSel, fail]);

  // Changes waiting, and the chosen album's photos after the draft.
  useEffect(() => {
    let live = true;
    if (!draft) return;
    const ref = node && !node.deleted ? node.ref : null;
    call("albums/preview_album_draft", { draft_id: draft.draft_id, album_ref: ref })
      .then(async (p) => {
        if (!live) return;
        setPreview(p);
        if (genSel) return; // a generated sub-album's photos come from its group
        if (!p.photo_ids.length) {
          setPhotos([]);
          return;
        }
        const page = await call("filters/list_photos", {
          filter: makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: p.photo_ids }]),
          page_size: p.photo_ids.length,
        });
        const byId = new Map(page.items.map((x) => [x.photo_id, x]));
        if (live) setPhotos(p.photo_ids.map((id) => byId.get(id)).filter((x): x is PhotoSummary => !!x));
      })
      .catch((e) => live && fail(e, "Changes waiting"));
    return () => {
      live = false;
    };
  }, [draft, node?.ref, node?.deleted, fail, filterTick, genSel]);

  // --- changes ------------------------------------------------------------------------------
  const opening = () => notify("The draft is still opening; try again in a moment.");

  const addChange = useCallback(
    async (change: NewDraftChange): Promise<AlbumDraft | null> => {
      if (!draft) {
        notify("The draft is still opening; try again in a moment.");
        return null;
      }
      try {
        const d = await call("albums/add_album_draft_change", { draft_id: draft.draft_id, change });
        setDraft(d);
        return d;
      } catch (e) {
        fail(e, "Album change");
        return null;
      }
    },
    [draft, notify, fail],
  );

  /** Refuse a change to a protected album, or to one inside a protected album, and say why and
   *  what to do (controls are never refused silently). `what` finishes "turn Protect off on X to …". */
  const guardProtected = (ref: string, what: string): boolean => {
    const p = protectedBy(nodes, ref);
    if (!p) return false;
    const n = findNode(nodes, ref);
    notify(
      p.ref === ref || !n
        ? `${p.name} is protected: turn Protect off on ${p.name} to ${what}.`
        : `${p.name} is protected, and ${n.name} is inside it: turn Protect off on ${p.name} to ${what}.`,
      "warn",
    );
    return true;
  };

  /** The create change of an album made in this draft, when no later change uses that album. */
  const freshCreate = (n: EdNode | undefined) => {
    if (!draft || !n?.ref.startsWith("new:")) return undefined;
    const seq = Number(n.ref.slice(4));
    const used = draft.changes.some(
      (c) => c.seq !== seq && [c.album_ref, c.payload.parent_ref, c.payload.into_ref].includes(n.ref),
    );
    return used ? undefined : draft.changes.find((c) => c.seq === seq && c.change_type === "create");
  };

  /** Change an album made in this draft by making it again with the new settings. The engine
   *  checks a new album only against its parent's kind (a later convert inside a protected album
   *  is refused), so a new album inside a protected one can still become a filter album. */
  const remake = async (n: EdNode, patch: { name?: string; membership?: Membership; filter_id?: number; scope?: Scope }) => {
    const made = freshCreate(n);
    if (!draft || !made) return false;
    const was = made.payload as { name: string; parent_ref?: string | null; membership?: Membership; filter_id?: number; scope?: Scope };
    const payload: Record<string, unknown> = { name: was.name, parent_ref: was.parent_ref ?? null, membership: was.membership ?? "hand_picked" };
    if (was.filter_id !== undefined) payload.filter_id = was.filter_id;
    if (was.scope !== undefined) payload.scope = was.scope;
    Object.assign(payload, patch);
    if (payload.membership !== "filter") {
      delete payload.filter_id;
      delete payload.scope;
    }
    try {
      await call("albums/remove_album_draft_change", { draft_id: draft.draft_id, seq: made.seq });
    } catch (e) {
      fail(e, "Album change");
      return false;
    }
    const d = await addChange({ change_type: "create", album_ref: null, payload });
    const seq = d?.changes.at(-1)?.seq;
    if (seq !== undefined) {
      setSelected(`new:${seq}`);
      setPending((p) => (p && p.ref === n.ref ? { ...p, ref: `new:${seq}` } : p));
    }
    return !!d;
  };

  const newAlbum = async (membership: Membership = "hand_picked"): Promise<string | null> => {
    if (membership === "filter") {
      // A filter album needs its filter and where it looks: it starts hand-picked, Filter chosen.
      const ref = await newAlbum("hand_picked");
      if (ref) setPending({ ref, filterId: null, scope: null });
      return ref;
    }
    let parentRef: string | null = node && !node.deleted ? node.ref : null;
    if (node?.membership === "filter") parentRef = node.parentRef; // nothing hand-picked goes inside a filter album
    const d = await addChange({ change_type: "create", album_ref: null, payload: { name: freeName(nodes), membership, parent_ref: parentRef } });
    if (d) {
      const seq = d.changes.at(-1)?.seq;
      if (parentRef) setFolded((f) => new Set([...f].filter((r) => r !== parentRef)));
      if (seq !== undefined) setSelected(`new:${seq}`);
      notify(
        membership === "none"
          ? "A new album that holds albums waits in the draft. Name it, put albums in it, then Write."
          : "A new album waits in the draft. Name it, choose how it gets its photos, then Write.",
      );
      return seq !== undefined ? `new:${seq}` : null;
    }
    return null;
  };

  const renaming = useRef<string | null>(null);
  const rename = async () => {
    if (!node) return;
    const name = nameText.trim();
    if (name === node.name || renaming.current === name) return;
    if (!name || name.includes("|") || name.length > 100) {
      notify(!name ? "An album needs a name." : name.includes("|") ? "An album name cannot contain |." : "An album name can be at most 100 characters.", "warn");
      setNameText(node.name);
      return;
    }
    if (guardProtected(node.ref, "rename it")) {
      setNameText(node.name);
      return;
    }
    renaming.current = name;
    try {
      if (freshCreate(node)) await remake(node, { name });
      else await addChange({ change_type: "rename", album_ref: node.ref, payload: { name } });
    } finally {
      renaming.current = null;
    }
  };

  const setMembership = async (m: Membership) => {
    if (!node) return;
    if (m === shownMembership) return;
    const fresh = !!freshCreate(node);
    if (!fresh && guardProtected(node.ref, "change how it gets its photos")) return;
    if (m === "filter") {
      if (childrenOf(nodes, node.ref).some((c) => !c.deleted && c.membership !== "filter")) {
        notify(`${node.name} holds albums that are not filter albums, and nothing hand-picked can go inside a filter album. Move them out first.`, "warn");
        return;
      }
      setPending({ ref: node.ref, filterId: node.filterId, scope: null });
      return;
    }
    if (parent?.membership === "filter") {
      notify(`${parent.name} is a filter album: only filter albums can go inside it.`, "warn");
      return;
    }
    setPending(null);
    if (m === node.membership) return;
    if (fresh) {
      await remake(node, { membership: m });
      return;
    }
    await addChange({ change_type: "convert", album_ref: node.ref, payload: { membership: m } });
    if (node.membership === "hand_picked") notify(`${node.name} will lose its hand-picked photos when this is written (they stay in the archive).`, "warn");
  };

  const finishPending = async (p: Pending) => {
    if (p.filterId === null || !p.scope) {
      setPending(p);
      return;
    }
    const n = findNode(nodes, p.ref);
    const settings = { membership: "filter" as const, filter_id: p.filterId, scope: p.scope };
    const done = n && freshCreate(n)
      ? await remake(n, settings)
      : !!(await addChange({ change_type: "convert", album_ref: p.ref, payload: settings }));
    if (done) setPending(null);
  };

  const chooseFilter = async (id: number) => {
    if (!node) return;
    if (pend) return finishPending({ ...pend, filterId: id });
    if (freshCreate(node) && node.scope && id !== node.filterId) return void (await remake(node, { membership: "filter", filter_id: id, scope: node.scope }));
    if (guardProtected(node.ref, "change its filter")) return;
    if (id !== node.filterId) await addChange({ change_type: "set_settings", album_ref: node.ref, payload: { filter_id: id } });
  };

  const chooseScope = async (s: Scope) => {
    if (!node) return;
    if (pend) return finishPending({ ...pend, scope: s });
    if (freshCreate(node) && node.filterId !== null && s !== node.scope) return void (await remake(node, { membership: "filter", filter_id: node.filterId, scope: s }));
    if (guardProtected(node.ref, "change where its filter looks")) return;
    if (s !== node.scope) await addChange({ change_type: "set_settings", album_ref: node.ref, payload: { scope: s } });
  };

  const toggleWriteTags = async () => {
    if (!node) return;
    if (shownMembership === "hand_picked") {
      notify("Hand-picked albums always write their path into the photos as a tag.");
      return;
    }
    if (shownMembership === "none" || pend) {
      notify(shownMembership === "none" ? "This album holds other albums only, so it has no photos to tag." : "Choose its saved filter and where it looks first.");
      return;
    }
    if (guardProtected(node.ref, "change whether it writes tags")) return;
    await addChange({ change_type: "set_settings", album_ref: node.ref, payload: { write_tags: !node.writeTags } });
  };

  const setGroupBy = async (levels: string[]) => {
    if (!node) return;
    if (pend) {
      notify("Choose its saved filter and where it looks first; then group it.");
      return;
    }
    if (guardProtected(node.ref, "change its grouping")) return;
    await addChange({ change_type: "set_settings", album_ref: node.ref, payload: { group_by: levels } });
  };

  const setSuggest = async (id: number | null) => {
    if (!node) return;
    if (guardProtected(node.ref, "change its suggestions")) return;
    setSuggestOpen(false);
    if (id === shownSuggest) return;
    await addChange({ change_type: "set_settings", album_ref: node.ref, payload: { suggest_filter_id: id } });
  };

  /** Photos the draft already adds to an album. */
  const addedIn = (ref: string): number[] =>
    changes.filter((c) => c.change_type === "add_photos" && c.album_ref === ref).flatMap((c) => ((c.payload as { photo_ids?: number[] }).photo_ids ?? []));

  const addPhotos = async (ids: number[]) => {
    if (!node) return;
    if (!ids.length) return notify("Tick the photos to add first: click a photo's tick box.");
    const d = await addChange({ change_type: "add_photos", album_ref: node.ref, payload: { photo_ids: ids } });
    if (d) notify(`${ids.length} photo${ids.length === 1 ? "" : "s"} wait${ids.length === 1 ? "s" : ""} in the draft to join ${node.name}. Write adds them.`);
  };

  const makeSeparate = async (g: GenRef & { label: string }) => {
    try {
      const a = await call("albums/create_album_from_generated", { album_id: g.albumId, keys: g.keys });
      notify(`Made the album ${a.path.join(" › ")} from ${g.label}, with ${photoWords(a.photo_count)}.`, "done");
      await reloadBase();
      setGenSel(null);
      setSelected(String(a.album_id));
      onChanged();
    } catch (e) {
      fail(e, "Make a separate album");
    }
  };

  const setFlag = async (kind: "protected" | "pinned") => {
    if (!node) return;
    if (node.isNew) {
      notify(`Write ${node.name} first; then it can be ${kind === "protected" ? "protected" : "pinned"}.`);
      return;
    }
    try {
      const id = Number(node.ref);
      if (kind === "protected") await call("albums/set_album_protected", { album_id: id, protected: !node.isProtected });
      else await call("albums/set_album_pinned", { album_id: id, pinned: !node.isPinned });
      const on = kind === "protected" ? !node.isProtected : !node.isPinned;
      notify(`${node.name} is ${on ? "" : "no longer "}${kind}.`, "done");
      await reloadBase();
      onChanged();
    } catch (e) {
      fail(e, kind === "protected" ? "Protect" : "Pin");
    }
  };

  const move = async (ref: string, parentRef: string | null) => {
    const n = findNode(nodes, ref);
    if (!n) return;
    const target = findNode(nodes, parentRef);
    if (n.parentRef === parentRef) {
      notify(`${n.name} is there already.`);
      return;
    }
    if (parentRef !== null && isWithin(nodes, parentRef, ref)) {
      notify(`${n.name} cannot go inside itself or an album below it.`, "warn");
      return;
    }
    if (n.deleted || target?.deleted) {
      notify("That album is being deleted in this draft; take the delete back first.", "warn");
      return;
    }
    if (guardProtected(ref, "move albums out of it")) return;
    if (parentRef !== null && guardProtected(parentRef, "move albums into it")) return;
    if (target?.membership === "filter" && n.membership !== "filter") {
      notify(`${target.name} is a filter album: nothing hand-picked can go inside it.`, "warn");
      return;
    }
    if (parentRef === null && n.membership === "filter" && n.scope !== "archive") {
      notify(`${n.name} looks ${SCOPE_WORDS[n.scope ?? "parent"]}, which means nothing at the top level. Choose The whole archive first.`, "warn");
      return;
    }
    const d = await addChange({ change_type: "move", album_ref: ref, payload: { parent_ref: parentRef, position: null } });
    if (d) setSelected(ref);
  };

  const remove = async () => {
    if (!node) {
      notify("Choose the album to delete first.");
      return;
    }
    if (node.deleted) {
      notify(`${node.name} is already being deleted in this draft.`);
      return;
    }
    if (guardProtected(node.ref, "delete it")) return;
    const locked = nodes.find((n) => n.isProtected && n.ref !== node.ref && isWithin(nodes, n.ref, node.ref));
    if (locked) {
      notify(`${locked.name} inside ${node.name} is protected: turn Protect off on ${locked.name} to delete ${node.name}.`, "warn");
      return;
    }
    const d = await addChange({ change_type: "delete", album_ref: node.ref, payload: {} });
    if (d) notify(`Deleting ${node.name} waits for Write. Its photos stay in the archive.`);
  };

  const removeChange = async (seq: number) => {
    if (!draft) return opening();
    try {
      const made = `new:${seq}`;
      const later = changes.filter((c) => c.seq > seq && (c.album_ref === made || (c.payload as Record<string, unknown>).parent_ref === made)).reverse();
      for (const c of later) await call("albums/remove_album_draft_change", { draft_id: draft.draft_id, seq: c.seq });
      if (pending?.ref === made) setPending(null);
      setDraft(await call("albums/remove_album_draft_change", { draft_id: draft.draft_id, seq }));
    } catch (e) {
      fail(e, "Take back");
    }
  };

  /** Delete the saved filters built for this draft that no album uses; returns their names. */
  const dropMade = async (draftId: string): Promise<string[]> => {
    const made = madeFilters(draftId);
    localStorage.removeItem(madeKey(draftId));
    if (!made.length) return [];
    const gone: string[] = [];
    const list = await loadSavedFilters(true).catch(() => [] as SavedFilterInfo[]);
    for (const m of made) {
      const f = list.find((x) => x.filter_id === m.id);
      if (!f || f.used_in_count > 0) continue;
      try {
        await call("filters/delete_saved_filter", { filter_id: m.id });
        gone.push(f.name);
      } catch {
        // kept: something uses it after all
      }
    }
    return gone;
  };

  const discard = async () => {
    if (!draft) return opening();
    const made = madeFilters(draft.draft_id);
    if (!changes.length && !pending && !made.length) {
      notify("Nothing waiting to discard.");
      return;
    }
    try {
      await call("albums/delete_album_draft", { draft_id: draft.draft_id });
      setPending(null);
      if (selected?.startsWith("new:")) setSelected(null);
      const gone = await dropMade(draft.draft_id);
      const also = gone.length ? ` and the filter${gone.length === 1 ? "" : "s"} ${gone.map((n) => `“${n}”`).join(", ")} built for them` : "";
      notify(`Discarded ${changes.length} change${changes.length === 1 ? "" : "s"}${also}. Nothing was written.`, "done");
      setFilterTick((t) => t + 1);
      await freshDraft();
    } catch (e) {
      fail(e, "Discard");
    }
  };

  const write = async () => {
    if (!draft) return opening();
    if (pend || pending) {
      const n = findNode(nodes, pending?.ref ?? null);
      notify(`Choose ${pending?.filterId === null ? "the saved filter and " : ""}where ${n ? `"${n.name}"` : "the album"}'s filter looks before writing.`, "warn");
      return;
    }
    if (!changes.length) {
      notify("Nothing to write yet. Changes to albums wait here until Write.");
      return;
    }
    const bad = preview?.changes.find((c) => c.problem);
    if (bad) {
      notify(`${bad.description}: ${bad.problem}. Take that change back or change it first.`, "warn");
      return;
    }
    try {
      const r = await call("albums/update_albums_from_draft", { draft_id: draft.draft_id });
      localStorage.removeItem(madeKey(draft.draft_id));
      notify(`Written: ${r.albums_changed} album${r.albums_changed === 1 ? "" : "s"} changed.`, "done");
      if (selected && r.created[selected] !== undefined) setSelected(String(r.created[selected]));
      await reloadBase();
      await freshDraft();
      onChanged();
    } catch (e) {
      if (e instanceof ApiCallError && typeof e.details.problem === "string") notify(`Nothing was written: ${e.details.problem}`, "error");
      else fail(e, "Write");
    }
  };

  const undo = async () => {
    if (pending) {
      setPending(null);
      return;
    }
    if (changes.length) {
      const last = changes[changes.length - 1];
      const words = preview?.changes.find((c) => c.seq === last.seq)?.description ?? "the last change";
      await removeChange(last.seq);
      notify(`Took back: ${words}.`);
      return;
    }
    try {
      const entry = await call("albums/undo_album_change", {});
      notify(`Undone: ${entry.description}`, "done");
      await reloadBase();
      onChanged();
    } catch (e) {
      fail(e, "Undo");
    }
  };

  const close = () => {
    if (changes.length) notify(`Your ${changes.length} album change${changes.length === 1 ? " is" : "s are"} kept as a draft, not written yet.`);
    onClose();
  };

  // --- keys ---------------------------------------------------------------------------------
  const keyRef = useRef({ rows, selected, focusPhoto, photos, write, undo, remove, close });
  keyRef.current = { rows, selected, focusPhoto, photos, write, undo, remove, close };
  useEffect(() => {
    // On the document, so the editor's keys never reach Photo Review's own key handler on window.
    const onKey = (e: KeyboardEvent) => {
      if (document.querySelector(".large-view, .ae-window")) return;
      e.stopPropagation();
      if (document.querySelector(".al-fb")) return; // the filter builder over the editor has its own keys
      const k = keyRef.current;
      const ctrl = e.ctrlKey || e.metaKey;
      if (ctrl && (e.key === "s" || e.key === "S")) {
        e.preventDefault();
        void k.write();
        return;
      }
      if (ctrl && (e.key === "z" || e.key === "Z") && !isTyping(e.target)) {
        e.preventDefault();
        void k.undo();
        return;
      }
      if (e.key === "Escape") {
        if (isTyping(e.target)) (e.target as HTMLElement).blur();
        else k.close();
        return;
      }
      if (isTyping(e.target) || ctrl) return;
      const i = k.rows.findIndex((r) => r.node.ref === k.selected);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const next = k.rows[Math.max(0, Math.min(k.rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
        if (next) {
          setGenSel(null);
          setSelected(next.node.ref);
        }
      } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && k.selected) {
        e.preventDefault();
        const ref = k.selected;
        setFolded((f) => {
          const n = new Set(f);
          if (e.key === "ArrowLeft") n.add(ref);
          else n.delete(ref);
          return n;
        });
      } else if (e.key === "Delete") {
        e.preventDefault();
        void k.remove();
      } else if (e.key === " " && k.focusPhoto !== null) {
        e.preventDefault();
        onOpenLarge(
          k.photos.map((p) => p.photo_id),
          k.focusPhoto,
        );
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onOpenLarge]);


  // --- render -------------------------------------------------------------------------------
  const choose = (ref: string) => {
    setGenSel(null);
    setSelected(ref);
  };
  const liveCount = nodes.filter((n) => !n.deleted).length;
  const effects = new Map((preview?.changes ?? []).map((c) => [c.seq, c]));
  const pendNode = pending ? findNode(nodes, pending.ref) : undefined;
  const pendWords = pending?.filterId === null ? "Choose its saved filter and where it looks" : "Choose where its filter looks";
  // A convert that finishes a new album in the same draft reads as part of its "New album" line.
  const createOf = (c: DraftChange) => (c.album_ref?.startsWith("new:") && changes.some((x) => x.change_type === "create" && `new:${x.seq}` === c.album_ref) ? c.album_ref : null);
  const lines = changes.filter((c) => !(c.change_type === "convert" && createOf(c)));
  const pendInLine = !!pendNode && pendNode.isNew && lines.some((c) => c.change_type === "create" && `new:${c.seq}` === pendNode.ref);
  const lineCount = lines.length + (pendNode && !pendInLine ? 1 : 0);
  const writeLabel = pendNode
    ? `Choose where “${pendNode.name}” looks to write`
    : changes.length
      ? `Write ${lineCount} change${lineCount === 1 ? "" : "s"}`
      : "Write";
  const moveOptions = nodes.filter((n) => !n.deleted && node && !isWithin(nodes, n.ref, node.ref));
  const fold = (ref: string) =>
    setFolded((f) => {
      const s = new Set(f);
      if (s.has(ref)) s.delete(ref);
      else s.add(ref);
      return s;
    });

  const genRows = (albumId: number, parentKey: string, depth: number): JSX.Element[] =>
    (gen.get(parentKey) ?? []).flatMap((g) => {
      const ref: GenRef = { albumId, keys: g.keys };
      const key = genKey(ref);
      const open = genOpen.has(key);
      const levels = findNode(nodes, String(albumId))?.groupBy.length ?? 0;
      const kids = g.has_children && g.keys.length < levels;
      const on = genSel !== null && genKey(genSel) === key;
      const row = (
        <li key={key} role="treeitem" aria-selected={on} aria-expanded={kids ? open : undefined}>
          <div className={`al-row al-gen${on ? " on" : ""}`} style={{ paddingLeft: 6 + depth * 16 }}>
            <button
              className="al-chev"
              aria-label={kids ? (open ? `Fold ${g.label}` : `Open ${g.label}`) : `${g.label} holds no sub-albums`}
              onClick={() => {
                if (!kids) return;
                setGenOpen((s) => {
                  const n = new Set(s);
                  if (n.has(key)) n.delete(key);
                  else n.add(key);
                  return n;
                });
                if (!open && !gen.has(key)) void loadGen(ref);
              }}
            >
              {kids ? open ? <ChevronDown size={ICON} /> : <ChevronRight size={ICON} /> : null}
            </button>
            <button
              className="al-row-label"
              onClick={() => {
                setSelected(String(albumId));
                setGenSel({ ...ref, label: g.label, count: g.count });
              }}
            >
              <span className="al-icon-gap" />
              <span className="al-name">{g.label}</span>
              <span className="count">{g.count.toLocaleString()}</span>
            </button>
          </div>
        </li>
      );
      return [row, ...(kids && open ? genRows(albumId, key, depth + 1) : [])];
    });

  const treeRow = ({ node: n, depth }: { node: EdNode; depth: number }) => {
    const isGrouped = grouped(n) && (gen.get(n.ref)?.length ?? 0) > 0;
    const kids = childrenOf(nodes, n.ref).length > 0 || isGrouped;
    const isOpen = !folded.has(n.ref);
    const on = selected === n.ref && !genSel;
    return (
      <Fragment key={n.ref}>
        <li role="treeitem" aria-selected={on} aria-expanded={kids ? isOpen : undefined}>
          <div
            className={`al-row${on ? " on" : ""}${n.deleted ? " gone" : ""}${drag && drag !== n.ref ? " drop" : ""}`}
            style={{ paddingLeft: 6 + depth * 16 }}
            draggable
            onDragStart={() => setDrag(n.ref)}
            onDragEnd={() => setDrag(null)}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (drag && drag !== n.ref) void move(drag, n.ref);
              setDrag(null);
            }}
          >
            <button className="al-chev" aria-label={kids ? (isOpen ? `Fold ${n.name}` : `Open ${n.name}`) : `${n.name} holds no albums`} onClick={() => fold(n.ref)}>
              {kids ? isOpen ? <ChevronDown size={ICON} /> : <ChevronRight size={ICON} /> : null}
            </button>
            <button className="al-row-label" onClick={() => choose(n.ref)}>
              <AlbumIcon membership={pending?.ref === n.ref ? "filter" : n.membership} />
              <span className="al-name">{n.name}</span>
              {n.changed && <span className={`al-dot${n.isNew && pending?.ref !== n.ref ? " new" : ""}`} aria-label={n.isNew ? "new, not written yet" : "changed, not written yet"} />}
              {n.deleted && <span className="al-red small">deleted</span>}
              <span className="spacer" />
              {n.isPinned && <Pin size={12} className="al-mark" aria-label="Pinned" />}
              {n.isProtected && <Lock size={12} className="al-mark" aria-label="Protected" />}
              {n.exportEnabled && <Upload size={12} className="al-mark" aria-label="Exported" />}
              <span className="count">{n.isNew ? "" : n.count.toLocaleString()}</span>
            </button>
          </div>
        </li>
        {isGrouped && isOpen && genRows(Number(n.ref), n.ref, depth + 1)}
      </Fragment>
    );
  };

  const filterLabel = shownFilterId !== null ? `“${filterName(shownFilterId)}”` : "";
  const scopeLabel =
    shownScope === "parent" && parent ? `within ${parent.name}` : shownScope === "album" && top ? `within the whole album ${top.name}` : shownScope === "archive" ? "the whole archive" : "";
  const levels = node?.groupBy ?? [];
  const withLevels = (path: string) => {
    const names = lineOf(nodes, node?.ref ?? null)
      .reverse()
      .map((x) => `“${x.name}”`);
    return `Albums › ${path}, plus ${names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0]}`;
  };

  return (
    <div className="al-window" role="dialog" aria-label="Albums">
      <div className="al-top">
        <BackToPhotos onBack={close} escHint />
        <PanelTop size={15} aria-hidden="true" />
        <strong>Albums</strong>
        <span className="muted">
          {liveCount} album{liveCount === 1 ? "" : "s"} · changes are kept as a draft until you press Write
        </span>
        <span className="spacer" />
        {tools}
        <button className="btn ghost" aria-label="Close" onClick={close}>
          <X size={16} />
        </button>
      </div>

      <aside className="al-tree-pane">
        <div className="al-tools">
          <button className="btn" aria-label="New album" onClick={() => void newAlbum()}>
            <Plus size={14} aria-hidden="true" /> Album
          </button>
          <span className="spacer" />
          <button className="btn ghost" aria-label="New album that holds albums" title="New album that holds albums" onClick={() => void newAlbum("none")}>
            <FolderPlus size={15} />
          </button>
          <button className="btn ghost" aria-label="Delete album" title="Delete album" onClick={() => void remove()}>
            <Trash2 size={15} />
          </button>
        </div>
        {nodes.some((n) => n.isPinned && !n.deleted) && (
          <div className="al-pinned">
            <div className="al-label">Pinned</div>
            {nodes
              .filter((n) => n.isPinned && !n.deleted)
              .map((n) => (
                <button key={n.ref} className="al-pinned-row" onClick={() => choose(n.ref)}>
                  <Pin size={12} aria-hidden="true" /> {n.name}
                </button>
              ))}
          </div>
        )}
        {base === null ? (
          <p className="muted al-pad">Loading…</p>
        ) : !rows.length ? (
          <div className="al-tree-empty">
            <strong>No albums yet</strong>
            <span>+ Album makes one. It waits here, not written, until you press Write.</span>
          </div>
        ) : (
          <ul className="al-tree" role="tree" aria-label="Album tree">
            {rows.map(treeRow)}
          </ul>
        )}
        {drag && (
          <div
            className="al-top-drop"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              void move(drag, null);
              setDrag(null);
            }}
          >
            Drop here to move it to the top level
          </div>
        )}
        <p className="muted small al-pad al-foot-note">
          Drag an album to move it. <em>Italic</em> albums are made by grouping and can't be moved on their own.
        </p>
      </aside>

      <section className="al-settings" aria-label="Album settings">
        {genSel && node ? (
          <>
            <div className="al-section">
              <div className="muted small">Made by grouping {pathWords(nodes, node.ref)}</div>
              <div className="al-title al-gen-title">{genSel.label}</div>
            </div>
            <div className="al-section">
              <p>
                This sub-album is made by grouping {node.name} by {levelWords(levels)}. It changes as photos come and go, and can't be moved or renamed on
                its own.
              </p>
              <button className="btn" onClick={() => void makeSeparate(genSel)}>
                Make a separate album from this
              </button>
              <p className="muted small">A new filter album beside {node.name}, holding these photos now and later. It acts at once.</p>
            </div>
          </>
        ) : !node ? (
          <>
            <div className="al-section">
              <div className="al-title">{base?.length ? "Make an album" : "Make your first album"}</div>
              <span className="muted">
                {base?.length ? "Or choose an album in the tree to change it." : "Choose how it gets its photos. You can change it later; nothing is written until you press Write."}
              </span>
            </div>
            <div className="al-section">
              <div className="al-start" role="group" aria-label="Make an album">
                {(Object.keys(MEMBERSHIP_WORDS) as Membership[]).map((m) => (
                  <button key={m} className="al-start-kind" onClick={() => void newAlbum(m)}>
                    <AlbumIcon membership={m} size={18} />
                    <span>
                      <strong>{START_WORDS[m].title}</strong>
                      <span className="muted">{START_WORDS[m].note}</span>
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </>
        ) : (
          <>
            <div className="al-section">
              <div className="muted small">{parent ? `In ${pathWords(nodes, parent.ref)}` : "At the top level"}</div>
              <input
                className="input wide al-title"
                aria-label="Album name"
                value={nameText}
                onChange={(e) => setNameText(e.target.value)}
                onBlur={() => void rename()}
                onKeyDown={(e) => {
                  // Enter keeps the name at once (a window without focus gets no blur event).
                  if (e.key !== "Enter") return;
                  void rename();
                  (e.target as HTMLInputElement).blur();
                }}
              />
              {node.deleted && <p className="al-red small">This album is deleted when the draft is written. Take the change back below to keep it.</p>}
            </div>

            <div className="al-section">
              <div className="al-head">
                <strong>How it gets its photos</strong>
              </div>
              <div className="al-kinds" role="radiogroup" aria-label="How it gets its photos">
                {(Object.keys(MEMBERSHIP_WORDS) as Membership[]).map((m) => (
                  <button key={m} role="radio" aria-checked={shownMembership === m} className={`al-kind${shownMembership === m ? " on" : ""}`} onClick={() => void setMembership(m)}>
                    <strong>{MEMBERSHIP_WORDS[m].title}</strong>
                    <span className="small">{MEMBERSHIP_WORDS[m].note}</span>
                  </button>
                ))}
              </div>
            </div>

            {shownMembership === "filter" && (
              <>
                <SavedFilterPicker value={shownFilterId} onChange={(id) => void chooseFilter(id)} onBuild={() => setBuilding({ initial: null })} onUseReview={reviewFilter ? () => setBuilding({ initial: reviewFilter }) : undefined} version={filterTick} />
                <ScopeChoice
                  name="editor-scope"
                  filter={savedFilter}
                  parent={parent ? { id: parent.isNew ? null : Number(parent.ref), name: parent.name } : null}
                  top={top && parent ? { id: top.isNew ? null : Number(top.ref), name: top.name } : null}
                  value={shownScope}
                  onChange={(s) => void chooseScope(s)}
                />
                <GroupLevels levels={levels} onChange={(l) => void setGroupBy(l)} onFull={() => notify(`An album can be grouped by at most ${MAX_LEVELS} levels. Remove one first.`)} />
              </>
            )}

            {shownMembership === "hand_picked" ? (
              <>
                <div className="al-section">
                  <div className="al-head">
                    <strong>Tags it writes</strong>
                  </div>
                  <p className="small">{withLevels(pathWords(nodes, node.ref))}. Added to a photo when it joins, removed when it leaves.</p>
                </div>
                <div className="al-section">
                  <Switch
                    on={shownSuggest !== null || suggestOpen}
                    label="Suggest photos"
                    note="Shows photos that match a saved filter but aren't in the album yet. Nothing is added without you."
                    onToggle={() => (shownSuggest !== null ? void setSuggest(null) : setSuggestOpen(!suggestOpen))}
                  />
                  {(shownSuggest !== null || suggestOpen) && (
                    <div className="al-indent">
                      <SavedFilterPicker label="" choose="Choose the filter that suggests photos" value={shownSuggest} onChange={(id) => void setSuggest(id)} />
                    </div>
                  )}
                </div>
              </>
            ) : shownMembership === "none" ? (
              <div className="al-section muted">It holds only the albums inside it. Its photo count is everything in them.</div>
            ) : (
              shownMembership === "filter" && (
                <div className="al-section">
                  <Switch
                    on={node.writeTags}
                    label="Write as tags"
                    note={`Off: shown in the app only. On: ${withLevels(pathWords(nodes, node.ref))} go into the files${levels.length ? ", generated sub-albums included" : ""}.`}
                    onToggle={() => void toggleWriteTags()}
                  />
                </div>
              )
            )}

            <div className="al-section al-pair">
              <Switch
                on={node.isProtected}
                label="Protect"
                icon={<Lock size={12} className="al-switch-icon" aria-hidden="true" />}
                note="Can't be deleted, nor its albums"
                onToggle={() => void setFlag("protected")}
              />
              <Switch
                on={node.isPinned}
                label="Pin"
                icon={<Pin size={12} className="al-switch-icon" aria-hidden="true" />}
                note="First in the sidebar and on the phone"
                onToggle={() => void setFlag("pinned")}
              />
            </div>

            <ExportSection key={node.ref} albumId={node.isNew ? null : Number(node.ref)} albumName={node.name} onChanged={() => void reloadBase()} />

            <div className="al-section">
              <div className="al-head">
                <strong>Move to</strong>
                <span className="muted small">or drag it in the tree</span>
              </div>
              <select
                className="input wide"
                aria-label="Move to"
                value=""
                onChange={(e) => {
                  const v = e.target.value;
                  if (v) void move(node.ref, v === "top" ? null : v);
                }}
              >
                <option value="">Choose where to move {node.name}</option>
                <option value="top">Top level</option>
                {moveOptions.map((n) => (
                  <option key={n.ref} value={n.ref}>
                    {pathWords(nodes, n.ref)}
                  </option>
                ))}
              </select>
            </div>
          </>
        )}
      </section>

      <section className="al-photos" aria-label="Album photos">
        {node && genSel ? (
          <>
            <div className="al-photos-head">
              <strong>{photoWords(genSel.count)}</strong>
              <span className="muted">
                {genSel.label}, grouped from {node.name}
              </span>
            </div>
            <PhotoGrid photos={photos} focus={focusPhoto} onFocus={setFocusPhoto} onOpen={(id) => onOpenLarge(photos.map((x) => x.photo_id), id)} />
          </>
        ) : !node ? (
          <EmptyPane
            membership={null}
            title={base?.length ? "Choose an album" : "Your photos, in albums"}
            text={
              base?.length
                ? "Its photos show here. Choose one in the tree, or make another with + Album."
                : `An album gathers photos: by hand, by a saved filter that keeps it up to date as photos come in, or by holding other albums. Make one on the left.`
            }
          />
        ) : (
          node && (
            <>
              <div className="al-photos-head">
                <div className="al-col">
                  {shownMembership === "none" ? (
                    <strong>Holds other albums only</strong>
                  ) : shownMembership === "filter" && shownFilterId === null ? (
                    <strong>Choose its saved filter to see its photos</strong>
                  ) : pend && !pend.scope ? (
                    <strong>Choose where it looks to see its photos</strong>
                  ) : (
                    <>
                      <strong>
                        {photoWords(preview?.photo_count ?? 0)}
                        {shownMembership === "filter" ? " match" : ""}
                      </strong>
                      <span className="muted">{shownMembership === "filter" ? [filterLabel, scopeLabel].filter(Boolean).join(", ") : "Added by hand"}</span>
                    </>
                  )}
                </div>
                <span className="spacer" />
                {shownMembership === "hand_picked" && <ViewSwitch finding={finding} onChange={setFinding} />}
              </div>
              {shownMembership === "hand_picked" && finding ? (
                <FindToAdd albumId={node.isNew ? null : Number(node.ref)} albumName={node.name} added={addedIn(node.ref)} onAdd={(ids) => void addPhotos(ids)} />
              ) : (
                <>
                  {shownMembership === "hand_picked" && shownSuggest !== null && (
                    <Suggestions
                      albumId={node.isNew ? null : Number(node.ref)}
                      filterId={shownSuggest}
                      filterName={filterName(shownSuggest)}
                      added={addedIn(node.ref)}
                      onAdd={(ids) => void addPhotos(ids)}
                    />
                  )}
                  {shownMembership === "none" ? (
                    <EmptyPane
                      membership="none"
                      title={`${node.name} holds albums`}
                      text={
                        childrenOf(nodes, node.ref).length
                          ? "Its photos are the photos of the albums inside it; choose one of them in the tree to see its photos."
                          : "Put albums inside it: with it chosen, + Album makes one inside, or drag an album onto it in the tree."
                      }
                      action={childrenOf(nodes, node.ref).length ? undefined : { label: `+ Album inside ${node.name}`, run: () => void newAlbum() }}
                    />
                  ) : shownMembership === "filter" && shownFilterId === null ? (
                    <EmptyPane
                      membership="filter"
                      title="Choose its saved filter"
                      text="A filter album holds the photos its saved filter matches, now and as new photos come in. Choose one on the left, or build a new one."
                      action={{ label: "+ Build a new filter here…", run: () => setBuilding({ initial: null }) }}
                      second={reviewFilter ? { label: "Use the filter from Photo Review", run: () => setBuilding({ initial: reviewFilter }) } : undefined}
                    />
                  ) : pend && !pend.scope ? (
                    <EmptyPane
                      membership="filter"
                      title="Choose where it looks"
                      text={`${filterLabel} is chosen. Choose where its filter looks, on the left, and its photos show here.`}
                    />
                  ) : !photos.length && preview ? (
                    shownMembership === "hand_picked" ? (
                      <EmptyPane
                        membership="hand_picked"
                        title={`Nothing in ${node.name} yet`}
                        text="Find photos to add them here, or select photos in Photo Review and press A."
                        action={{ label: "Find photos to add", run: () => setFinding(true) }}
                      />
                    ) : (
                      <EmptyPane membership="filter" title="No photos match" text={`No photo matches ${filterLabel} ${scopeLabel}. Change its filter or where it looks.`} />
                    )
                  ) : (
                    <PhotoGrid photos={photos} focus={focusPhoto} onFocus={setFocusPhoto} onOpen={(id) => onOpenLarge(photos.map((x) => x.photo_id), id)} />
                  )}
                  {(preview?.photo_count ?? 0) > photos.length && photos.length > 0 && <p className="muted small al-pad">The first {photos.length} are shown.</p>}
                </>
              )}
            </>
          )
        )}
      </section>

      <footer className="al-changes" aria-label="Changes waiting">
        {!changes.length && !pending ? (
          <span className="muted">Nothing waiting. Changes to albums show here, with what each one does, before anything is written.</span>
        ) : (
          <div className="al-change-list">
            <strong className="al-amber">
              {lineCount} change{lineCount === 1 ? "" : "s"} not written yet
            </strong>
            <ul>
              {lines.map((c) => {
                const fx = effects.get(c.seq);
                const finishing = changes.find((x) => x.change_type === "convert" && x.album_ref === `new:${c.seq}`);
                const words = changeWords(c, nodes, base ?? [], filterName);
                const waiting = pendInLine && pendNode?.ref === `new:${c.seq}`;
                const effect = (finishing && effects.get(finishing.seq)?.effect) || fx?.effect || "";
                const problem = fx?.problem ?? (finishing ? effects.get(finishing.seq)?.problem : null);
                return (
                  <li key={c.seq} className={problem ? "al-red" : ""}>
                    <span className={`al-dot${c.change_type === "create" && !waiting ? " new" : ""}`} />
                    <span>{words.title}</span>
                    {waiting ? <span className="al-amber">{pendWords}</span> : <span className="muted">{effect || words.fallback}</span>}
                    {fx?.knock_on.map((k) => (
                      <span key={k.album_id} className="muted">
                        {k.path.join(" › ")}: {k.join ? `${k.join} join` : ""}
                        {k.join && k.leave ? ", " : ""}
                        {k.leave ? `${k.leave} leave` : ""} ({k.before} to {k.after})
                      </span>
                    ))}
                    {problem && <span>{problem}</span>}
                    <button className="link muted al-take-back" aria-label={`Take back change ${c.seq}`} title="Take this change back" onClick={() => void removeChange(c.seq)}>
                      <X size={12} />
                    </button>
                  </li>
                );
              })}
              {pendNode && !pendInLine && (
                <li className="al-amber">
                  <span className="al-dot" />
                  <span>Make “{pendNode.name}” a filter album</span>
                  <span className="muted">{pendWords}</span>
                </li>
              )}
            </ul>
          </div>
        )}
        <span className="spacer" />
        {(changes.length > 0 || !!pending) && (
          <>
            <button className="btn" onClick={() => void discard()}>
              Discard
            </button>
            <button className={`btn ${pendNode ? "al-amber-btn" : "primary"}`} onClick={() => void write()}>
              {writeLabel} <span className="kbd">Ctrl+S</span>
            </button>
          </>
        )}
      </footer>

      {building && node && (
        <AlbumFilterBuilder
          albumName={node.name}
          filterId={building.initial ? null : shownFilterId}
          initial={building.initial}
          onClose={() => setBuilding(null)}
          onUse={(id, inPlace, made) => {
            setBuilding(null);
            if (made && draft) localStorage.setItem(madeKey(draft.draft_id), JSON.stringify([...madeFilters(draft.draft_id), made]));
            setFilterTick((t) => t + 1);
            if (!inPlace) void chooseFilter(id);
          }}
        />
      )}
    </div>
  );
}

/** The start cards' words: what each kind of album is, for someone who has none yet. */
const START_WORDS: Record<Membership, { title: string; note: string }> = {
  hand_picked: { title: "Hand-picked album", note: "You choose the photos, one by one or many at once." },
  filter: { title: "Filter album", note: "A saved filter decides, such as a year or a place. New photos join by themselves." },
  none: { title: "Album that holds albums", note: "Holds other albums only, such as Family or Trips." },
};

/** An empty pane that says what goes here and how: never a bare "nothing". */
function EmptyPane({ membership, title, text, action, second }: {
  membership: Membership | null;
  title: string;
  text: string;
  action?: { label: string; run: () => void };
  second?: { label: string; run: () => void };
}) {
  return (
    <div className="al-empty">
      <span className="al-empty-icon">{membership ? <AlbumIcon membership={membership} size={22} /> : <Images size={22} strokeWidth={1.75} aria-hidden="true" />}</span>
      <strong>{title}</strong>
      <span className="al-empty-text">{text}</span>
      {(action || second) && (
        <span className="al-empty-acts">
          {action && (
            <button className="btn primary" onClick={action.run}>
              {action.label}
            </button>
          )}
          {second && (
            <button className="btn" onClick={second.run}>
              {second.label}
            </button>
          )}
        </span>
      )}
    </div>
  );
}

function PhotoGrid({ photos, focus, onFocus, onOpen }: { photos: PhotoSummary[]; focus: number | null; onFocus: (id: number) => void; onOpen: (id: number) => void }) {
  if (!photos.length) return <p className="muted al-none">No photos to show.</p>;
  return (
    <div className="al-thumbs" role="grid" aria-label="Photos in the album">
      {photos.map((p) => (
        <PhotoCell key={p.photo_id} photo={p} photoId={p.photo_id} size="small" selected={focus === p.photo_id} focused={focus === p.photo_id} onClick={(id) => onFocus(id)} onDoubleClick={onOpen} />
      ))}
    </div>
  );
}
