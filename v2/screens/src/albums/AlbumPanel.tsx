/**
 * The album view's right panel (mockup frames 3 to 7), in this order: the kind ("Smart album fills
 * itself" / "Hand-picked album you add the photos"); Name, always at the top, the same place for a
 * new album and an existing one; Inside; for a smart album the line "Its rules are the bar above
 * the photos", then Group into sub-albums (for an album made from a folder tree instead "Shown as its
 * folders": it opens as the folders on the drive, CC-083) and whether its name goes into the files; Who can see it;
 * Protect and Pin; Export; and at the bottom Change kind and Delete album.
 * An existing album saves each change at once; a new album keeps them until Create.
 */
import { Filter as FilterIcon, PanelTop, Trash2, Upload } from "lucide-react";
import { useEffect, useState, type RefObject } from "react";
import { call } from "../api/client";
import type { AlbumDetail, AlbumNode } from "../api/types";
import { Modal } from "../components/Dialogs";
import { Switch } from "../components/Switch";
import { useNotices } from "../state/notices";
import { ExportSection } from "./ExportSection";
import { GroupLevels, MAX_LEVELS } from "./GroupLevels";
import { InsideChoice } from "./InsideChoice";
import { nameProblem } from "./NewAlbumDialog";
import { photoWords } from "./tree";
import { undoTreeChange } from "./albumUndo";
import { WhoCanSee } from "./WhoCanSee";

export interface NewAlbumForm {
  name: string;
  parent: number | null;
  people: number[];
  protect: boolean;
  pin: boolean;
  groupBy: string[];
}

export function AlbumPanel({ albums, detail, smart, newForm, onForm, nameRef, onSaved, onUndone, onDeleted, onToHandPicked, onToSmart }: {
  albums: AlbumNode[];
  /** The album shown; null for a new one (newForm then holds its settings until Create). */
  detail: AlbumDetail | null;
  smart: boolean;
  newForm: NewAlbumForm | null;
  onForm: (f: NewAlbumForm) => void;
  nameRef: RefObject<HTMLInputElement>;
  onSaved: (d: AlbumDetail) => void;
  /** A change to this album was taken back: show the album as it is again. */
  onUndone: (albumId: number) => void;
  onDeleted: () => void;
  onToHandPicked: (d: AlbumDetail) => void;
  onToSmart: () => void;
}) {
  const { notify, fail } = useNotices();
  const [name, setName] = useState("");
  const [confirm, setConfirm] = useState<null | { kind: "delete"; albums: number; losing: number } | { kind: "hand" }>(null);
  const [exportOpen, setExportOpen] = useState(false);
  useEffect(() => setName(detail?.name ?? ""), [detail?.album_id, detail?.name]);

  if (!detail && !newForm) return <aside className="al-right" aria-label="Album settings" />;

  /** Save one setting at once, with its Undo: `back` sets it to what it was. */
  const id = detail?.album_id ?? 0;
  const save = async (what: string, run: () => Promise<AlbumDetail>, said: string, back: () => Promise<unknown>) => {
    try {
      onSaved(await run());
      notify(said, "done", { label: "Undo", run: () => back().then(() => onUndone(id)) });
    } catch (e) {
      fail(e, what);
      if (detail) setName(detail.name);
    }
  };
  const rename = () => {
    if (!detail || name.trim() === detail.name) return;
    const problem = nameProblem(name);
    if (problem) {
      setName(detail.name);
      return notify(problem, "warn");
    }
    void save("Rename", () => call("albums/update_album", { album_id: id, changes: { name: name.trim() } }), `Renamed ${detail.name} to ${name.trim()}.`, undoTreeChange(id));
  };
  const form = newForm;
  const people = form ? form.people : detail!.shared_with;
  const isProtected = form ? form.protect : detail!.is_protected;
  const isPinned = form ? form.pin : detail!.is_pinned;
  const groupBy = form ? form.groupBy : detail!.group_by;

  const askDelete = async () => {
    if (!detail) return;
    if (detail.is_protected) return notify(`${detail.name} is protected so it can't be deleted by mistake. Switch Protect off first.`);
    try {
      const p = await call("albums/preview_delete_album", { album_id: id });
      setConfirm({ kind: "delete", albums: p.albums, losing: p.photos_losing_tags });
    } catch (e) {
      fail(e, "Delete album");
    }
  };
  const doDelete = async () => {
    try {
      await call("albums/delete_album", { album_id: id });
      notify(`Deleted the album ${detail!.name}. Its photos are still in Photos.`, "done", {
        label: "Undo",
        run: () =>
          undoTreeChange(id)().then(() => {
            onDeleted();
            return `The album ${detail!.name} is back, with its photos.`;
          }),
      });
      setConfirm(null);
      onDeleted();
    } catch (e) {
      fail(e, "Delete album");
    }
  };
  const toHand = async () => {
    try {
      const d = await call("albums/set_album_membership", { album_id: id, membership: "hand_picked" });
      notify(`${d.name} is hand-picked now: it keeps its ${photoWords(d.photo_count)} and no longer fills itself.`, "done", { label: "Undo", run: () => undoTreeChange(id)().then(() => onUndone(id)) });
      setConfirm(null);
      onToHandPicked(d);
    } catch (e) {
      fail(e, "Change to hand-picked");
    }
  };
  const changeKind = () => {
    if (!detail) return;
    if (detail.is_protected) return notify(`${detail.name} is protected: switch Protect off before changing its kind.`);
    if (smart) setConfirm({ kind: "hand" });
    else onToSmart();
  };

  return (
    <aside className="al-right" aria-label="Album settings">
      <div className="al-p-section">
        <div className="al-kind-line">
          <span className={`al-kind-pill${smart ? " smart" : ""}`}>
            {smart ? <FilterIcon size={11} aria-hidden="true" /> : <PanelTop size={11} aria-hidden="true" />} {smart ? "Smart album" : "Hand-picked album"}
          </span>
          <span className="muted">{smart ? "fills itself" : "you add the photos"}</span>
        </div>
        <label className="al-field">
          <span>Name</span>
          <input
            ref={nameRef}
            className="input wide al-name-input"
            aria-label="Name"
            placeholder="Name this album"
            value={form ? form.name : name}
            onChange={(e) => (form ? onForm({ ...form, name: e.target.value }) : setName(e.target.value))}
            onBlur={() => !form && rename()}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
              if (e.key === "Escape" && !form) setName(detail!.name);
            }}
          />
        </label>
        <InsideChoice
          albums={albums}
          smart={smart}
          self={detail?.album_id ?? null}
          value={form ? form.parent : detail!.parent_id}
          onChange={(parent) => (form ? onForm({ ...form, parent }) : parent !== detail!.parent_id && void save("Inside", () => call("albums/set_album_parent", { album_id: id, parent_id: parent }), `Moved ${detail!.name} ${parent === null ? "to the top level" : `into ${albums.find((a) => a.album_id === parent)?.name ?? "the album"}`}.`, undoTreeChange(id)))}
        />
        {smart && (
          <>
            <p className="al-rules-note">
              <FilterIcon size={12} aria-hidden="true" /> Its rules are the bar above the photos. Change them there, the same way as in Photos.
            </p>
            {detail?.is_folder_tree ? (
              <div className="al-section" aria-label="Shown as its folders">
                <div className="al-head">
                  <strong>Shown as its folders</strong>
                </div>
                <p className="muted">
                  Opens as the folders it came from on your drive, every level. Choose Folders or List at the top of the album. Drag photos onto a folder to move them there.
                </p>
              </div>
            ) : (
              <GroupLevels
                levels={groupBy}
                onChange={(levels) => (form ? onForm({ ...form, groupBy: levels }) : void save("Group into sub-albums", () => call("albums/update_album", { album_id: id, changes: { group_by: levels as never } }), `Changed how ${detail!.name} is grouped.`, () => call("albums/update_album", { album_id: id, changes: { group_by: detail!.group_by as never } })))}
                onFull={() => notify(`A smart album can be grouped by up to ${MAX_LEVELS} levels. Take one away first.`)}
              />
            )}
            {detail && (
              <Switch
                on={detail.write_tags}
                label={detail.is_folder_tree ? "Write its folder names into the photo files" : "Write its name into the photo files"}
                note={detail.is_folder_tree ? "As tags such as Xmas|2025, so other apps see them. Off: shown in this app only." : "As a tag, so other apps see it. Off: shown in this app only."}
                onToggle={() => void save("Write its name into the files", () => call("albums/update_album", { album_id: id, changes: { write_tags: !detail.write_tags } }), `${detail.name}: its name ${detail.write_tags ? "no longer goes" : "goes"} into the photo files.`, () => call("albums/update_album", { album_id: id, changes: { write_tags: detail.write_tags } }))}
              />
            )}
          </>
        )}
      </div>
      <div className="al-p-section">
        <strong className="al-p-title">Who can see it</strong>
        <WhoCanSee
          people={people}
          onChange={(ids) => (form ? onForm({ ...form, people: ids }) : void save("Who can see it", () => call("albums/set_album_shared_with", { album_id: id, person_ids: ids }), `Changed who can see ${detail!.name}.`, () => call("albums/set_album_shared_with", { album_id: id, person_ids: detail!.shared_with })))}
        />
      </div>
      <div className="al-p-section">
        <Switch
          on={isProtected}
          label="Protect"
          note="Can't be deleted by mistake."
          onToggle={() => (form ? onForm({ ...form, protect: !form.protect }) : void save("Protect", () => call("albums/set_album_protected", { album_id: id, protected: !detail!.is_protected }), `Protect is ${detail!.is_protected ? "off" : "on"} for ${detail!.name}.`, undoTreeChange(id)))}
        />
        <Switch
          on={isPinned}
          label="Pin"
          note="Shows first in the sidebar."
          onToggle={() => (form ? onForm({ ...form, pin: !form.pin }) : void save("Pin", () => call("albums/set_album_pinned", { album_id: id, pinned: !detail!.is_pinned }), `${detail!.name} is ${detail!.is_pinned ? "no longer pinned" : "pinned"}.`, () => call("albums/set_album_pinned", { album_id: id, pinned: detail!.is_pinned })))}
        />
      </div>
      <div className="al-p-section">
        <div className="al-export-line">
          <Upload size={13} aria-hidden="true" /> <strong>Export</strong> <span className="muted">{detail?.export_enabled ? "On" : "Off"}</span>
          <span className="spacer" />
          <button className="link" onClick={() => (detail ? setExportOpen(true) : notify("Create the album first, then set up its export."))}>
            Set up export…
          </button>
        </div>
        <p className="muted small">Keep a copy of this album on a photo frame card, a shared folder or Google Photos.</p>
      </div>
      {detail && (
        <div className="al-p-foot">
          <button className="link" onClick={changeKind}>
            {smart ? "Change to hand-picked" : "Change to smart album"}
          </button>
          <span className="spacer" />
          <button className="link al-danger" onClick={() => void askDelete()}>
            <Trash2 size={12} aria-hidden="true" /> Delete album
          </button>
        </div>
      )}
      {confirm?.kind === "delete" && detail && (
        <Modal
          title="Delete album"
          onClose={() => setConfirm(null)}
          className="al-dialog"
          foot={
            <>
              <span className="spacer" />
              <button className="btn ghost" onClick={() => setConfirm(null)}>
                Cancel
              </button>
              <button className="btn danger" onClick={() => void doDelete()}>
                Delete album
              </button>
            </>
          }
        >
          <p>
            Delete <strong>{detail.name}</strong>
            {confirm.albums > 1 ? ` and the ${confirm.albums - 1} album${confirm.albums === 2 ? "" : "s"} inside it` : ""}? The photos stay in Photos.
          </p>
          {confirm.losing > 0 && <p className="muted small">{photoWords(confirm.losing)} lose the album's tag; their files are updated when changes are written.</p>}
        </Modal>
      )}
      {confirm?.kind === "hand" && detail && (
        <Modal
          title="Change to hand-picked"
          onClose={() => setConfirm(null)}
          className="al-dialog"
          foot={
            <>
              <span className="spacer" />
              <button className="btn ghost" onClick={() => setConfirm(null)}>
                Cancel
              </button>
              <button className="btn primary" onClick={() => void toHand()}>
                Change to hand-picked
              </button>
            </>
          }
        >
          <p>
            <strong>{detail.name}</strong> keeps the {photoWords(detail.photo_count)} it holds now and stops filling itself. Its rules are let go.
          </p>
        </Modal>
      )}
      {exportOpen && detail && (
        <Modal title={`Export ${detail.name}`} onClose={() => setExportOpen(false)} className="al-dialog al-export-dialog">
          <ExportSection albumId={detail.album_id} albumName={detail.name} onChanged={() => void call("albums/get_album", { album_id: id }).then(onSaved, () => undefined)} />
        </Modal>
      )}
    </aside>
  );
}
