/**
 * The cover wall (mockup frame 2), where the Albums tab opens: "All albums N", New album and New
 * smart album; an All / Hand-picked / Smart switch and Sort. Albums are grouped by what they sit
 * in: Pinned first, then one group per album that holds albums (its heading opens it), then "Not
 * in a group" for the top-level albums that hold none. Each cover shows its first photo, its name
 * and count, and "Smart" and "Shared" marks. Covers can be dragged onto another cover or a heading
 * to put them inside it. Right-click a cover: Open, Choose its cover… (opens the album, where a photo's
 * right-click has Set as album cover) and Use its first photo as cover (CC-062). EmptyAlbums is the start with no albums at all (frame 9).
 */
import { ChevronDown, Filter as FilterIcon, FolderOpen, ImageMinus, ImageUp, PanelTop, Plus, Users } from "lucide-react";
import { useState, type DragEvent, type ReactNode } from "react";
import type { AlbumNode, PhotoSummary } from "../api/types";
import { Popover } from "../components/Popover";
import { AlbumThumb } from "./covers";

type Show = "all" | "hand_picked" | "filter";
type Order = "name" | "count";

interface DropProps {
  onDragOver: (e: DragEvent) => void;
  onDragLeave: () => void;
  onDrop: (e: DragEvent) => void;
}

export function CoverWall({ albums, covers, onOpen, onChooseCover, onFirstPhotoCover, onNew, onNewSmart, dropProps, dragAlbum, dropOn, tools }: {
  albums: AlbumNode[];
  covers: Map<number, PhotoSummary | null>;
  onOpen: (id: number) => void;
  /** Open the album to pick the photo for its cover. */
  onChooseCover?: (id: number) => void;
  /** Go back to the album's first photo as its cover. */
  onFirstPhotoCover?: (id: number) => void;
  onNew: () => void;
  onNewSmart: () => void;
  dropProps: (key: string, target: number | null) => DropProps;
  dragAlbum: (id: number) => { draggable: boolean; onDragStart: (e: DragEvent) => void };
  dropOn: string | null;
  tools?: ReactNode;
}) {
  const [show, setShow] = useState<Show>("all");
  const [order, setOrder] = useState<Order>("name");
  const [sortOpen, setSortOpen] = useState(false);
  const [folded, setFolded] = useState<Set<string>>(new Set());
  const [menu, setMenu] = useState<string | null>(null);

  const shown = (list: AlbumNode[]) =>
    list
      .filter((a) => show === "all" || a.membership === show)
      .sort((a, b) => (order === "count" ? b.photo_count_with_sub_albums - a.photo_count_with_sub_albums : a.name.localeCompare(b.name)));
  const groups: { key: string; title: string; album: AlbumNode | null; items: AlbumNode[] }[] = [];
  groups.push({ key: "pinned", title: "Pinned", album: null, items: shown(albums.filter((a) => a.is_pinned)) });
  for (const p of albums.filter((a) => a.has_children)) {
    groups.push({ key: `g${p.album_id}`, title: p.path.join(" › "), album: p, items: shown(albums.filter((a) => a.parent_id === p.album_id)) });
  }
  groups.push({ key: "loose", title: "Not in a group", album: null, items: shown(albums.filter((a) => a.parent_id === null && !a.has_children && !a.is_pinned)) });

  const cover = (a: AlbumNode, group: string) => {
    const key = `${group}:${a.album_id}`;
    return (
      <li key={key}>
        <button
          className={`al-cover${dropOn === key ? " drop" : ""}`}
          onClick={() => onOpen(a.album_id)}
          onContextMenu={(e) => {
            e.preventDefault();
            setMenu(key);
          }}
          {...dragAlbum(a.album_id)}
          {...dropProps(key, a.album_id)}
        >
          <span className="al-cover-img">
            <AlbumThumb photo={covers.get(a.album_id)} size="medium" big smart={a.membership === "filter"} />
            <span className="al-cover-marks">
              {a.membership === "filter" && (
                <span className="al-badge">
                  <FilterIcon size={10} aria-hidden="true" /> Smart
                </span>
              )}
              {a.shared_with.length > 0 && (
                <span className="al-badge">
                  <Users size={10} aria-hidden="true" /> Shared
                </span>
              )}
            </span>
          </span>
          <span className="al-cover-name">
            <strong>{a.name}</strong> <span className="muted">{a.photo_count_with_sub_albums.toLocaleString()}</span>
          </span>
        </button>
        {menu === key && (
          <Popover onClose={() => setMenu(null)} className="al-cover-menu" label={`${a.name}: cover`}>
            <button className="menu-item" onClick={() => { setMenu(null); onOpen(a.album_id); }}>
              <FolderOpen size={15} aria-hidden="true" /> Open {a.name}
            </button>
            <button className="menu-item" onClick={() => { setMenu(null); (onChooseCover ?? onOpen)(a.album_id); }}>
              <ImageUp size={15} aria-hidden="true" /> Choose its cover…
            </button>
            <button className="menu-item" onClick={() => { setMenu(null); onFirstPhotoCover?.(a.album_id); }}>
              <ImageMinus size={15} aria-hidden="true" /> Use its first photo as cover
            </button>
          </Popover>
        )}
      </li>
    );
  };

  return (
    <div className="al-window al-tab al-wall-window" role="region" aria-label="Albums">
      <div className="al-wall-top">
        <strong>All albums</strong> <span className="muted">{albums.length.toLocaleString()}</span>
        <button className="btn" onClick={onNew}>
          <Plus size={14} aria-hidden="true" /> New album
        </button>
        <button className="btn" onClick={onNewSmart}>
          <FilterIcon size={13} aria-hidden="true" /> New smart album
        </button>
        <span className="spacer" />
        {tools}
        <div className="seg al-show" role="group" aria-label="Show">
          {(
            [
              ["all", "All"],
              ["hand_picked", "Hand-picked"],
              ["filter", "Smart"],
            ] as const
          ).map(([k, words]) => (
            <button key={k} className={show === k ? "on" : ""} aria-pressed={show === k} onClick={() => setShow(k)}>
              {words}
            </button>
          ))}
        </div>
        <div className="shortcut-wrap">
          <button className="btn ghost al-sort" aria-expanded={sortOpen} onClick={() => setSortOpen(!sortOpen)}>
            <span className="muted">Sort</span> {order === "name" ? "Name" : "Most photos"} <ChevronDown size={12} aria-hidden="true" />
          </button>
          {sortOpen && (
            <Popover onClose={() => setSortOpen(false)} className="right" label="Sort albums">
              <ul className="menu-list-inline">
                {(
                  [
                    ["name", "Name"],
                    ["count", "Most photos"],
                  ] as const
                ).map(([k, words]) => (
                  <li key={k}>
                    <button
                      className="menu-item"
                      role="menuitemradio"
                      aria-checked={order === k}
                      onClick={() => {
                        setOrder(k);
                        setSortOpen(false);
                      }}
                    >
                      {words}
                    </button>
                  </li>
                ))}
              </ul>
            </Popover>
          )}
        </div>
      </div>
      <div className="al-wall">
        {groups
          .filter((g) => g.items.length > 0)
          .map((g) => (
            <section key={g.key} className="al-group" aria-label={g.title}>
              <div className={`al-group-head${dropOn === g.key ? " drop" : ""}`} {...(g.album ? dropProps(g.key, g.album.album_id) : {})}>
                <button
                  className="al-fold"
                  aria-label={folded.has(g.key) ? `Show ${g.title}` : `Fold ${g.title}`}
                  aria-expanded={!folded.has(g.key)}
                  onClick={() =>
                    setFolded((f) => {
                      const n = new Set(f);
                      if (n.has(g.key)) n.delete(g.key);
                      else n.add(g.key);
                      return n;
                    })
                  }
                >
                  <ChevronDown size={13} aria-hidden="true" />
                </button>
                {g.album ? (
                  <button className="link al-group-title" onClick={() => onOpen(g.album!.album_id)} title={`Open ${g.album.name}`}>
                    {g.title}
                  </button>
                ) : (
                  <strong className="al-group-title">{g.title}</strong>
                )}
                <span className="muted">{g.items.length}</span>
                {g.album && (
                  <span className="muted al-group-photos">
                    · {g.album.photo_count_with_sub_albums.toLocaleString()} {g.album.photo_count_with_sub_albums === 1 ? "photo" : "photos"}
                  </span>
                )}
              </div>
              {!folded.has(g.key) && <ul className="al-covers">{g.items.map((a) => cover(a, g.key))}</ul>}
            </section>
          ))}
        {groups.every((g) => !g.items.length) && <p className="muted al-pad">No {show === "filter" ? "smart" : "hand-picked"} albums yet.</p>}
      </div>
    </div>
  );
}

/** No albums yet (mockup frame 9): what the two kinds are, and how else albums are made. */
export function EmptyAlbums({ onNew, onNewSmart }: { onNew: () => void; onNewSmart: () => void }) {
  return (
    <div className="al-window al-tab al-view al-empty-window" role="region" aria-label="Albums">
      <aside className="al-left">
        <div className="al-left-tools">
          <button className="btn" onClick={onNew}>
            <Plus size={14} aria-hidden="true" /> New album
          </button>
          <button className="btn" onClick={onNewSmart}>
            <FilterIcon size={13} aria-hidden="true" /> New smart album
          </button>
        </div>
        <p className="muted al-pad">Your albums will be listed here.</p>
      </aside>
      <main className="al-middle al-none">
        <div className="al-empty">
          <span className="al-empty-icons">
            <span className="al-empty-icon">
              <PanelTop size={24} aria-hidden="true" />
            </span>
            <span className="al-empty-icon accent">
              <FilterIcon size={24} aria-hidden="true" />
            </span>
          </span>
          <h2>No albums yet</h2>
          <p>
            An <strong>album</strong> holds the photos you put in it. A <strong>smart album</strong> fills itself with photos that match what you ask for, like “5 stars, taken in 2024”.
          </p>
          <span className="al-row-gap">
            <button className="btn" onClick={onNew}>
              <Plus size={14} aria-hidden="true" /> New album
            </button>
            <button className="btn" onClick={onNewSmart}>
              <FilterIcon size={13} aria-hidden="true" /> New smart album
            </button>
          </span>
          <p className="muted small">You can also select photos in Photos and choose Add to album, or set up a search there and press Save as smart album.</p>
        </div>
      </main>
    </div>
  );
}
