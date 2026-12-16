/**
 * The album tree editor (Albums › Album editor…; Spec 7, Album tree editor; boards AlbumTree,
 * AlbumChanges, AlbumNew). The tree on the left, the chosen album's settings in the middle, its
 * photos on the right, and the changes waiting at the bottom. Every change to the tree is kept in a
 * draft (albums.add_album_draft_change) until Write (Ctrl+S); Discard throws the draft away, and an
 * unwritten draft is reopened next time. Protect and Pin act at once, as their own calls do.
 *
 * Rules shown before the engine is asked: a protected album cannot be deleted or moved out of;
 * nothing hand-picked goes inside a filter album; an album cannot go inside itself. The engine
 * checks every rule again and the changes list shows any it refuses.
 * Keys: arrows move through the tree (left and right fold), Ctrl+S writes, Ctrl+Z undoes, Delete
 * deletes the album, Space opens the clicked photo large, Esc closes.
 */
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiCallError, call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { AlbumDraft, DraftPreview, Membership, NewDraftChange, PhotoSummary, Scope } from "../api/types";
import { PhotoCell } from "../components/PhotoCell";
import { useNotices } from "../state/notices";
import { AlbumFilterBuilder } from "./AlbumFilterBuilder";
import { SavedFilterPicker, ScopeChoice, Switch, useSavedFilter } from "./parts";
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

const ExportWindow = lazy(() => import("../albumexport/ExportWindow").then((m) => ({ default: m.ExportWindow })));

const ICON: Record<Membership, string> = { hand_picked: "▢", filter: "▽", none: "❐" };
const SCOPE_WORDS: Record<Scope, string> = { parent: "within the parent", album: "within the whole album", archive: "the whole archive" };

interface Pending {
  ref: string;
  filterId: number | null;
  scope: Scope | null;
}

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

export function AlbumEditor({ onClose, onChanged, onOpenLarge }: {
  onClose: () => void;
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
  const [exportFor, setExportFor] = useState<number | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [building, setBuilding] = useState(false);
  /** Raised when the album's own saved filter is changed in place, so its counts and photos are asked again. */
  const [filterTick, setFilterTick] = useState(0);

  const reloadBase = useCallback(async () => {
    try {
      const list = await loadAlbums();
      setBase(list.map(fromNode));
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

  // Changes waiting, and the chosen album's photos after the draft.
  useEffect(() => {
    let live = true;
    if (!draft) return;
    const ref = node && !node.deleted ? node.ref : null;
    call("albums/preview_album_draft", { draft_id: draft.draft_id, album_ref: ref })
      .then(async (p) => {
        if (!live) return;
        setPreview(p);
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
  }, [draft, node?.ref, node?.deleted, fail, filterTick]);

  // --- changes ------------------------------------------------------------------------------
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

  const guardProtected = (ref: string, doing: string): boolean => {
    const p = protectedBy(nodes, ref);
    if (!p) return false;
    notify(`${p.name} is protected, so ${doing}. Switch Protect off first.`, "warn");
    return true;
  };

  const newAlbum = async () => {
    let parentRef: string | null = node && !node.deleted ? node.ref : null;
    if (node?.membership === "filter") parentRef = node.parentRef; // nothing hand-picked goes inside a filter album
    const d = await addChange({ change_type: "create", album_ref: null, payload: { name: freeName(nodes), membership: "hand_picked", parent_ref: parentRef } });
    if (d) {
      const seq = d.changes.at(-1)?.seq;
      if (parentRef) setFolded((f) => new Set([...f].filter((r) => r !== parentRef)));
      if (seq !== undefined) setSelected(`new:${seq}`);
      notify("A new hand-picked album waits in the draft. Name it, choose how it gets its photos, then Write.");
    }
  };

  const rename = async () => {
    if (!node) return;
    const name = nameText.trim();
    if (name === node.name) return;
    if (!name || name.includes("|") || name.length > 100) {
      notify(!name ? "An album needs a name." : name.includes("|") ? "An album name cannot contain |." : "An album name can be at most 100 characters.", "warn");
      setNameText(node.name);
      return;
    }
    if (guardProtected(node.ref, "it cannot be renamed")) {
      setNameText(node.name);
      return;
    }
    await addChange({ change_type: "rename", album_ref: node.ref, payload: { name } });
  };

  const setMembership = async (m: Membership) => {
    if (!node) return;
    if (m === shownMembership) return;
    if (guardProtected(node.ref, "how it gets its photos cannot change")) return;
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
    await addChange({ change_type: "convert", album_ref: node.ref, payload: { membership: m } });
    if (node.membership === "hand_picked") notify(`${node.name} will lose its hand-picked photos when this is written (they stay in the archive).`, "warn");
  };

  const finishPending = async (p: Pending) => {
    if (p.filterId === null || !p.scope) {
      setPending(p);
      return;
    }
    const d = await addChange({ change_type: "convert", album_ref: p.ref, payload: { membership: "filter", filter_id: p.filterId, scope: p.scope } });
    if (d) setPending(null);
  };

  const chooseFilter = async (id: number) => {
    if (!node) return;
    if (pend) return finishPending({ ...pend, filterId: id });
    if (guardProtected(node.ref, "its filter cannot change")) return;
    if (id !== node.filterId) await addChange({ change_type: "set_settings", album_ref: node.ref, payload: { filter_id: id } });
  };

  const chooseScope = async (s: Scope) => {
    if (!node) return;
    if (pend) return finishPending({ ...pend, scope: s });
    if (guardProtected(node.ref, "where it looks cannot change")) return;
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
    if (guardProtected(node.ref, "its settings cannot change")) return;
    await addChange({ change_type: "set_settings", album_ref: node.ref, payload: { write_tags: !node.writeTags } });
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
    if (guardProtected(ref, "nothing can be moved out of it")) return;
    if (parentRef !== null && guardProtected(parentRef, "nothing can be moved into it")) return;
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
    if (guardProtected(node.ref, "it cannot be deleted")) return;
    const locked = nodes.find((n) => n.isProtected && n.ref !== node.ref && isWithin(nodes, n.ref, node.ref));
    if (locked) {
      notify(`${locked.name} inside it is protected, so ${node.name} cannot be deleted. Switch Protect off first.`, "warn");
      return;
    }
    const d = await addChange({ change_type: "delete", album_ref: node.ref, payload: {} });
    if (d) notify(`Deleting ${node.name} waits for Write. Its photos stay in the archive.`);
  };

  const removeChange = async (seq: number) => {
    if (!draft) return;
    try {
      setDraft(await call("albums/remove_album_draft_change", { draft_id: draft.draft_id, seq }));
    } catch (e) {
      fail(e, "Take back");
    }
  };

  const discard = async () => {
    if (!draft) return;
    if (!changes.length && !pending) {
      notify("Nothing waiting to discard.");
      return;
    }
    try {
      await call("albums/delete_album_draft", { draft_id: draft.draft_id });
      setPending(null);
      if (selected?.startsWith("new:")) setSelected(null);
      notify(`Discarded ${changes.length} change${changes.length === 1 ? "" : "s"}. Nothing was written.`, "done");
      await freshDraft();
    } catch (e) {
      fail(e, "Discard");
    }
  };

  const write = async () => {
    if (!draft) return;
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
        if (next) setSelected(next.node.ref);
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
  const liveCount = nodes.filter((n) => !n.deleted).length;
  const effects = new Map((preview?.changes ?? []).map((c) => [c.seq, c]));
  const pendNode = pending ? findNode(nodes, pending.ref) : undefined;
  const writeLabel = pendNode
    ? `Choose where "${pendNode.name}" looks to write`
    : changes.length
      ? `Write ${changes.length} change${changes.length === 1 ? "" : "s"}`
      : "Write";
  const moveOptions = nodes.filter((n) => !n.deleted && node && !isWithin(nodes, n.ref, node.ref));

  const treeRow = ({ node: n, depth }: { node: EdNode; depth: number }) => {
    const kids = childrenOf(nodes, n.ref).length > 0;
    const isOpen = !folded.has(n.ref);
    return (
      <li key={n.ref} role="treeitem" aria-selected={selected === n.ref} aria-expanded={kids ? isOpen : undefined}>
        <div
          className={`al-row${selected === n.ref ? " on" : ""}${n.deleted ? " gone" : ""}${drag && drag !== n.ref ? " drop" : ""}`}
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
          <button
            className="al-chev"
            aria-label={kids ? (isOpen ? `Fold ${n.name}` : `Open ${n.name}`) : `${n.name} holds no albums`}
            onClick={() =>
              setFolded((f) => {
                const s = new Set(f);
                if (s.has(n.ref)) s.delete(n.ref);
                else s.add(n.ref);
                return s;
              })
            }
          >
            {kids ? (isOpen ? "⌄" : "›") : ""}
          </button>
          <button className="al-row-label" onClick={() => setSelected(n.ref)}>
            <span className="al-icon" aria-hidden="true">
              {ICON[n.membership]}
            </span>
            <span className="al-name">{n.name}</span>
            {n.changed && <span className={`al-dot${n.isNew ? " new" : ""}`} aria-label={n.isNew ? "new, not written yet" : "changed, not written yet"} />}
            {n.deleted && <span className="al-red small">deleted</span>}
            {n.isPinned && <span title="Pinned">📌</span>}
            {n.isProtected && <span title="Protected">🔒</span>}
            {n.exportEnabled && <span title="Exported">⇪</span>}
            <span className="count">{n.isNew ? "" : n.count.toLocaleString()}</span>
          </button>
        </div>
      </li>
    );
  };

  return (
    <div className="al-window" role="dialog" aria-label="Albums">
      <div className="al-top">
        <BackToPhotos onBack={close} escHint />
        <strong>Albums</strong>
        <span className="muted">
          {liveCount} album{liveCount === 1 ? "" : "s"} · changes are kept as a draft until you press Write
        </span>
        <span className="spacer" />
        <button className="btn ghost" aria-label="Close" onClick={close}>
          ×
        </button>
      </div>

      <aside className="al-tree-pane">
        <div className="al-tools">
          <button className="btn" onClick={() => void newAlbum()}>
            + Album
          </button>
          <span className="spacer" />
          <button className="btn ghost" aria-label="Delete album" title="Delete album" onClick={() => void remove()}>
            🗑
          </button>
        </div>
        {nodes.some((n) => n.isPinned && !n.deleted) && (
          <div className="al-pinned">
            <div className="al-label">Pinned</div>
            {nodes
              .filter((n) => n.isPinned && !n.deleted)
              .map((n) => (
                <button key={n.ref} className="al-pinned-row" onClick={() => setSelected(n.ref)}>
                  📌 {n.name}
                </button>
              ))}
          </div>
        )}
        {base === null ? (
          <p className="muted al-pad">Loading…</p>
        ) : !rows.length ? (
          <p className="muted al-pad">No albums yet. + Album makes one.</p>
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
        <p className="muted small al-pad">Drag an album to move it, or use Move to. Arrow keys move through the tree.</p>
      </aside>

      <section className="al-settings" aria-label="Album settings">
        {!node ? (
          <p className="muted al-pad">{base?.length ? "Choose an album in the tree." : "+ Album makes your first album."}</p>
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
                onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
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
                    <span className="muted small">{MEMBERSHIP_WORDS[m].note}</span>
                  </button>
                ))}
              </div>
            </div>

            {shownMembership === "filter" && (
              <>
                <SavedFilterPicker value={shownFilterId} onChange={(id) => void chooseFilter(id)} onBuild={() => setBuilding(true)} />
                <ScopeChoice
                  name="editor-scope"
                  filter={savedFilter}
                  parent={parent ? { id: parent.isNew ? null : Number(parent.ref), name: parent.name } : null}
                  top={top && parent ? { id: top.isNew ? null : Number(top.ref), name: top.name } : null}
                  value={shownScope}
                  onChange={(s) => void chooseScope(s)}
                />
              </>
            )}

            <div className="al-section">
              <Switch
                on={shownMembership === "hand_picked" || node.writeTags}
                label="Write as tags"
                note={`${shownMembership === "hand_picked" ? "Always on for hand-picked albums" : "Off: shown in the app only. On"}: Albums › ${pathWords(nodes, node.ref)} goes into the files.`}
                onToggle={() => void toggleWriteTags()}
              />
            </div>

            <div className="al-section al-pair">
              <Switch on={node.isProtected} label="Protect" note="Can't be deleted, nor its albums. Takes effect at once." onToggle={() => void setFlag("protected")} />
              <Switch on={node.isPinned} label="Pin" note="First in the sidebar and on the phone. Takes effect at once." onToggle={() => void setFlag("pinned")} />
            </div>

            <div className="al-section">
              <div className="al-head">
                <strong>Move to</strong>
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

            <div className="al-section">
              <div className="al-head">
                <strong>Export</strong>
                <span className="muted">{node.exportEnabled ? "On" : "Off"}</span>
                <span className="spacer" />
                <button
                  className="link"
                  onClick={() => (node.isNew ? notify(`Write ${node.name} first; then it can be exported.`) : setExportFor(Number(node.ref)))}
                >
                  Set up export…
                </button>
              </div>
              <p className="muted small">Copy this album out of the archive, to a photo frame's card, a shared folder or Google Photos.</p>
            </div>

            <div className="al-section">
              <button className="btn al-danger" onClick={() => void remove()}>
                Delete {node.name}
              </button>
            </div>
          </>
        )}
      </section>

      <section className="al-photos" aria-label="Album photos">
        {node && (
          <>
            <div className="al-photos-head">
              {shownMembership === "none" ? (
                <strong>Holds other albums only</strong>
              ) : pend && !pend.scope ? (
                <strong>Choose where it looks to see its photos</strong>
              ) : (
                <>
                  <strong>
                    {photoWords(preview?.photo_count ?? 0)}
                    {shownMembership === "filter" ? " match" : ""}
                  </strong>
                  {shownMembership === "filter" && shownScope && <span className="muted small">{SCOPE_WORDS[shownScope]}</span>}
                </>
              )}
            </div>
            {photos.length && !(pend && !pend.scope) ? (
              <div className="al-thumbs" role="grid" aria-label="Photos in the album">
                {photos.map((p) => (
                  <PhotoCell
                    key={p.photo_id}
                    photo={p}
                    photoId={p.photo_id}
                    size="small"
                    selected={focusPhoto === p.photo_id}
                    focused={focusPhoto === p.photo_id}
                    onClick={(id) => setFocusPhoto(id)}
                    onDoubleClick={(id) =>
                      onOpenLarge(
                        photos.map((x) => x.photo_id),
                        id,
                      )
                    }
                  />
                ))}
              </div>
            ) : (
              <p className="muted al-pad">No photos to show.</p>
            )}
            {(preview?.photo_count ?? 0) > photos.length && photos.length > 0 && <p className="muted small al-pad">The first {photos.length} are shown.</p>}
          </>
        )}
      </section>

      <footer className="al-changes" aria-label="Changes waiting">
        {!changes.length && !pending ? (
          <span className="muted">Nothing waiting. Changes to albums show here, with what each one does, before anything is written.</span>
        ) : (
          <div className="al-change-list">
            <strong className="al-amber">
              {changes.length} change{changes.length === 1 ? "" : "s"} not written yet
            </strong>
            <ul>
              {changes.map((c) => {
                const fx = effects.get(c.seq);
                return (
                  <li key={c.seq} className={fx?.problem ? "al-red" : ""}>
                    <span className="al-dot" />
                    <span>{fx?.description ?? c.change_type.replace("_", " ")}</span>
                    {fx?.effect && <span className="muted">{fx.effect}</span>}
                    {fx?.knock_on.map((k) => (
                      <span key={k.album_id} className="muted">
                        {k.path.join(" › ")}: {k.join ? `${k.join} join` : ""}
                        {k.join && k.leave ? ", " : ""}
                        {k.leave ? `${k.leave} leave` : ""}
                      </span>
                    ))}
                    {fx?.problem && <span>{fx.problem}</span>}
                    <button className="link muted" aria-label={`Take back change ${c.seq}`} onClick={() => void removeChange(c.seq)}>
                      ×
                    </button>
                  </li>
                );
              })}
              {pendNode && (
                <li className="al-amber">
                  <span className="al-dot" />
                  <span>Make {pendNode.name} a filter album</span>
                  <span className="muted">{pending?.filterId === null ? "Choose its saved filter and where it looks" : "Choose where its filter looks"}</span>
                </li>
              )}
            </ul>
          </div>
        )}
        <span className="spacer" />
        <button className="btn" onClick={() => void discard()}>
          Discard
        </button>
        <button className={`btn ${pendNode ? "al-amber-btn" : "primary"}`} onClick={() => void write()}>
          {writeLabel} <span className="kbd">Ctrl+S</span>
        </button>
      </footer>

      {building && node && (
        <AlbumFilterBuilder
          albumName={node.name}
          filterId={shownFilterId}
          onClose={() => setBuilding(false)}
          onUse={(id, inPlace) => {
            setBuilding(false);
            if (inPlace) setFilterTick((t) => t + 1);
            else void chooseFilter(id);
          }}
        />
      )}

      {exportFor !== null && (
        <Suspense fallback={<div className="ae-window" />}>
          <ExportWindow
            albumId={exportFor}
            onClose={() => {
              setExportFor(null);
              void reloadBase();
            }}
          />
        </Suspense>
      )}
    </div>
  );
}
