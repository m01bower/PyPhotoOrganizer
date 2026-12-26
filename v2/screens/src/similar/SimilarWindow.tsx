/**
 * Similar photos (Spec 3, Culling; Spec 7, Needs review › Similar photos): the stacks down the
 * left, oldest first, with the chosen stack's photos on the right, each with its closeness to the
 * suggested pick. Compare opens the stack side by side. "Look-alikes" searches from one photo,
 * within the time window or across the whole library whatever the dates (a WhatsApp copy, a print
 * scan, a copy with a wrong date). Stacks are settled one at a time, never in bulk.
 *
 * It opens in Photo Review's own layout, as Needs review and Duplicates do (ReviewPane's frame): the
 * sidebar stays on the left, "Similar photos" sits where the tabs are, the stacks take the middle and
 * the chosen stack takes the details column. Back to photos, × and Esc go back to the photos.
 *
 * The filter bar (CC-102, owner 26 Dec 2026: every photo window has it) narrows both tabs by date, folder, owner,
 * camera or any rule: the stacks with at least one photo it finds, and the look-alikes it finds.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { photoStore } from "../state/photoStore";
import { call } from "../api/client";
import { Thumb } from "../components/Thumb";
import { plainDate } from "../api/filters";
import type { Filter, GroupStatus, PhotoSummary, SimilarFacts, SimilarGroup, SimilarGroupDetail, SimilarPhoto } from "../api/types";
import { FilterBar } from "../components/FilterBar";
import { FilterWindow } from "../components/FilterWindow";
import { isEmptyFilter } from "../api/filters";
import { Images } from "lucide-react";
import { EmptyState, runMenu, useLibraryCount } from "../review/EmptyState";
import { useNotices } from "../state/notices";
import { closenessDetail, takenWords } from "./words";
import "./similar.css";
import { BackToPhotos } from "../components/BackToPhotos";
import { windowOver } from "../state/keyScope";
import { CloseButton } from "../components/CloseButton";

const STATUS_WORDS: Record<GroupStatus, string> = { open: "To look at", kept_all: "Kept all", settled: "Settled" };

interface Props {
  /** The photo to search from (the grid's focused photo), if any. */
  photoId: number | null;
  start?: "stacks" | "lookalikes";
  onCompare: (groupId: number) => void;
  /** Look-alikes: compare the ticked photos side by side (the compare view on a selection, CC-100). */
  onCompareIds?: (photoIds: number[]) => void;
  onOpenLarge: (ids: number[], start: number) => void;
  onClose: () => void;
  /** Bumped by Photo Review after a stack is decided, to reload the list. */
  refreshToken?: number;
}

const NO_FACTS: SimilarFacts = { has_time: true, camera: null, place: null };

/** The details under a photo (CC-100): when, which camera, the approved place, how alike. */
function Facts({ photo, facts = NO_FACTS, bits, lead }: { photo: PhotoSummary; facts?: SimilarFacts; bits: number | null; lead?: ReactNode }) {
  return (
    <figcaption className="similar-facts">
      {lead && <span>{lead}</span>}
      <span>{takenWords(photo.taken, facts.has_time)}</span>
      <span className="muted">{facts.camera ?? "Camera not known"}</span>
      {facts.place && <span className="muted">{facts.place}</span>}
      {bits !== null && <span>{closenessDetail(bits)}</span>}
    </figcaption>
  );
}

export function SimilarWindow({ photoId, start = "stacks", onCompare, onCompareIds, onOpenLarge, onClose, refreshToken = 0 }: Props) {
  const [tab, setTab] = useState(start);
  const [filter, setFilter] = useState<Filter | null>(null);
  const [filterWindow, setFilterWindow] = useState(false);
  const used = isEmptyFilter(filter) ? null : filter;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (windowOver(".similar-pane")) return;
      const t = e.target as HTMLElement | null;
      if (!(t && (t.tagName === "INPUT" || t.tagName === "SELECT"))) e.stopPropagation(); // not the grid's keys
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);
  const seg = (
    <div className="seg" role="group" aria-label="Stacks or look-alikes">
      <button className={tab === "stacks" ? "on" : ""} aria-pressed={tab === "stacks"} onClick={() => setTab("stacks")}>
        Stacks
      </button>
      <button className={tab === "lookalikes" ? "on" : ""} aria-pressed={tab === "lookalikes"} onClick={() => setTab("lookalikes")}>
        Look-alikes
      </button>
    </div>
  );
  return (
    <div className="rv-pane similar-pane" role="dialog" aria-label="Similar photos">
      <div className="tabs rv-tabs" role="tablist" aria-label="Tabs">
        <BackToPhotos onBack={onClose} escHint />
        <div className="tab active">
          <span role="tab" aria-selected="true" className="tab-btn">
            Similar photos
          </span>
        </div>
        <span className="spacer" />
        <CloseButton onClose={onClose} className="rv-close" />
      </div>
      <div className="similar-filter-bar">
        <FilterBar filter={used} onChange={setFilter} onOpenWindow={() => setFilterWindow(true)} />
      </div>
      <div className="rv-body similar-body">
        {tab === "stacks" ? (
          <Stacks seg={seg} filter={used} onCompare={onCompare} onOpenLarge={onOpenLarge} refreshToken={refreshToken} />
        ) : (
          <LookAlikes seg={seg} filter={used} photoId={photoId} onOpenLarge={onOpenLarge} onCompareIds={onCompareIds} />
        )}
      </div>
      {filterWindow && (
        <FilterWindow
          initial={used}
          base={null}
          canSave={false}
          showWords="Use these rules"
          onClose={() => setFilterWindow(false)}
          onShow={(f) => {
            setFilter(f);
            setFilterWindow(false);
          }}
        />
      )}
    </div>
  );
}

function Stacks({ seg, filter, onCompare, onOpenLarge, refreshToken }: { seg: ReactNode; filter: Filter | null; onCompare: (id: number) => void; onOpenLarge: Props["onOpenLarge"]; refreshToken: number }) {
  const { fail } = useNotices();
  const [status, setStatus] = useState<GroupStatus>("open");
  const [groups, setGroups] = useState<SimilarGroup[] | null>(null);
  const [cursor, setCursor] = useState("");
  const [total, setTotal] = useState<number | null>(null);
  const [chosen, setChosen] = useState<SimilarGroupDetail | null>(null);
  const [strips, setStrips] = useState<Record<number, PhotoSummary[]>>({});
  const library = useLibraryCount();

  const load = useCallback(
    async (more: string | null) => {
      try {
        const page = await call("similar/list_similar_groups", { status, cursor: more, page_size: 100, ...(filter ? { filter } : {}) });
        setGroups((g) => (more ? [...(g ?? []), ...page.items] : page.items));
        setCursor(page.next_cursor);
        setTotal(page.total ?? null);
      } catch (e) {
        setGroups([]);
        fail(e, "Listing the stacks");
      }
    },
    [status, filter, fail],
  );

  const listed = useRef<unknown>(null);
  useEffect(() => {
    // The same list read again (something changed elsewhere) keeps its place and the stack being looked at.
    if (listed.current !== load) {
      setGroups(null);
      setChosen(null);
    }
    listed.current = load;
    void load(null);
  }, [load, refreshToken]);

  const choose = useCallback(
    async (id: number) => {
      try {
        setChosen(await call("similar/get_similar_group", { group_id: id }));
      } catch (e) {
        fail(e, "Opening the stack");
      }
    },
    [fail],
  );

  // The first stack is open from the start, so its photos show at once.
  const open = groups?.some((g) => g.group_id === chosen?.group_id) ? chosen!.group_id : (groups?.[0]?.group_id ?? null);
  useEffect(() => {
    if (open !== null) void choose(open);
    else if (groups) setChosen(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- groups: a list read again opens the stack again
  }, [groups, choose]);

  // A few photos of each stack in the list (the first 40 stacks), to see which is which.
  const listKey = (groups ?? []).slice(0, 40).map((g) => g.group_id).join(",");
  useEffect(() => {
    const need = (groups ?? []).slice(0, 40).filter((g) => !strips[g.group_id]);
    if (!need.length) return;
    let live = true;
    Promise.all(
      need.map((g) =>
        call("similar/get_similar_group", { group_id: g.group_id })
          .then((d) => [g.group_id, d.members.slice(0, 3).map((m) => m.photo)] as const)
          .catch(() => [g.group_id, [] as PhotoSummary[]] as const),
      ),
    ).then((got) => live && setStrips((x) => ({ ...x, ...Object.fromEntries(got) })));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listKey]);

  return (
    <>
      <section className="rv-middle similar-list" aria-label="Stacks">
        <div className="rv-head">
          <div className="rv-head-row">
            <strong>Similar photos</strong>
            {total !== null && <span className="muted">{total.toLocaleString()} {total === 1 ? "stack" : "stacks"}</span>}
            {seg}
          </div>
          <div className="rv-why">Shots taken seconds apart, stacked so you keep the best. Click a stack to see it; Compare side by side to choose.</div>
        </div>
        <div className="seg">
          {(Object.keys(STATUS_WORDS) as GroupStatus[]).map((s) => (
            <button key={s} className={status === s ? "on" : ""} onClick={() => setStatus(s)}>
              {STATUS_WORDS[s]}
            </button>
          ))}
        </div>
        {groups === null ? (
          <p className="muted">Loading…</p>
        ) : groups.length === 0 ? (
          <p className="muted small">
            {filter
              ? "No stack here has a photo the filter finds. Take a rule off the filter bar to see more."
              : status === "open" ? "No stacks to look at." : status === "kept_all" ? "No stack kept whole yet." : "No stack settled yet."}
          </p>
        ) : (
          <ul className="stack-rows">
            {groups.map((g) => (
              <li key={g.group_id}>
                <button className={`stack-row${chosen?.group_id === g.group_id ? " on" : ""}`} onClick={() => void choose(g.group_id)} onDoubleClick={() => onCompare(g.group_id)}>
                  <span className="stack-strip">
                    {(strips[g.group_id] ?? []).map((p) => (
                      <Thumb key={p.photo_id} photo={p} size="small" inline />
                    ))}
                  </span>
                  <span className="stack-words">
                    <strong>{g.count} photos</strong>
                    <span className="muted">{g.first_taken ? plainDate(g.first_taken) : "No date"}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {cursor && (
          <button className="btn wide" onClick={() => void load(cursor)}>
            Show more{total !== null && groups ? ` (${total - groups.length} left)` : ""}
          </button>
        )}
      </section>
      <aside className="rv-panel similar-detail" aria-label="The stack">
        {groups !== null && groups.length === 0 && filter ? (
          <p className="muted">Nothing matches the filter.</p>
        ) : groups !== null && groups.length === 0 ? (
          library === 0 ? (
            <EmptyState
              icon={<Images size={30} strokeWidth={1.6} aria-hidden="true" />}
              title="No photos yet"
              actions={
                <button className="btn primary" onClick={() => runMenu("file.import")}>
                  Import…
                </button>
              }
            >
              Import photos first. Shots taken seconds apart are stacked here, so you keep the best.
            </EmptyState>
          ) : (
            <EmptyState
              title={status === "open" ? "Nothing left to check here" : status === "kept_all" ? "No stack kept whole yet" : "No stack settled yet"}
              actions={
                status === "open" ? (
                  <button className="btn" onClick={() => runMenu("file.utilities")}>
                    Open Utilities
                  </button>
                ) : (
                  <button className="btn" onClick={() => setStatus("open")}>
                    Show the stacks to look at
                  </button>
                )
              }
            >
              {status === "open"
                ? "Every stack has been looked at. Find similar photos, in Utilities, looks through the whole archive for bursts and near-copies again."
                : status === "kept_all"
                  ? "A stack where you keep every photo shows up here."
                  : "A stack where you chose the photos to keep shows up here."}
            </EmptyState>
          )
        ) : !chosen ? (
          <p className="muted">Loading the stack…</p>
        ) : (
          <>
            <div className="row-split">
              <span>
                <strong>{chosen.count} photos</strong> <span className="muted">{STATUS_WORDS[chosen.status]}</span>
              </span>
              <button className="btn primary" onClick={() => onCompare(chosen.group_id)}>
                Compare side by side
              </button>
            </div>
            <div className="similar-strip">
              {chosen.members.map((m, i) => (
                <figure key={m.photo.photo_id} className={`similar-thumb${m.photo.photo_id === chosen.pick_photo_id ? " pick" : ""}`}>
                  <button className="thumb-btn" onClick={() => onOpenLarge(chosen.members.map((x) => x.photo.photo_id), m.photo.photo_id)}>
                    <Thumb photo={m.photo} size="small" alt={m.photo.file_name} />
                  </button>
                  <Facts
                    photo={m.photo}
                    facts={m.facts}
                    bits={m.photo.photo_id === chosen.pick_photo_id ? null : m.closeness_bits}
                    lead={
                      <>
                        <strong>{String.fromCharCode(65 + i)}</strong> {m.photo.photo_id === chosen.pick_photo_id && "Sharpest"}
                        {m.decision && <span className="muted"> · {m.decision === "reject" ? "Trash" : m.decision.replace("_", " ")}</span>}
                      </>
                    }
                  />
                </figure>
              ))}
            </div>
          </>
        )}
      </aside>
    </>
  );
}

function LookAlikes({ seg, filter, photoId, onOpenLarge, onCompareIds }: { seg: ReactNode; filter: Filter | null; photoId: number | null; onOpenLarge: Props["onOpenLarge"]; onCompareIds?: Props["onCompareIds"] }) {
  const { fail, notify } = useNotices();
  const [scope, setScope] = useState<"time_window" | "whole_library">("whole_library");
  const [found, setFound] = useState<SimilarPhoto[] | null>(null);
  const [cursor, setCursor] = useState("");
  const [ticked, setTicked] = useState<number[]>([]);
  const tick = (id: number) => setTicked((t) => (t.includes(id) ? t.filter((x) => x !== id) : [...t, id]));
  const chosenIds = photoId === null ? [] : [photoId, ...ticked.filter((id) => id !== photoId)];
  const stackThese = async () => {
    try {
      const g = await call("similar/create_similar_stack", { photo_ids: chosenIds });
      notify(`Stacked: ${g.count} photos are now in one stack.`, "done", undefined, { final: "the stack stays; open it in Stacks and choose Keep all to keep them apart." });
      setTicked([]);
      setFound(null);
      void load(null);
    } catch (e) {
      fail(e, "Stacking the photos");
    }
  };

  const load = useCallback(
    async (more: string | null) => {
      if (photoId === null) return;
      try {
        const page = await call("similar/find_similar", { photo_id: photoId, scope, cursor: more, page_size: 100, ...(filter ? { filter } : {}) });
        setFound((f) => (more ? [...(f ?? []), ...page.items] : page.items));
        setCursor(page.next_cursor);
      } catch (e) {
        setFound([]);
        fail(e, "Finding look-alikes");
      }
    },
    [photoId, scope, filter, fail],
  );

  useEffect(() => {
    setFound(null);
    setTicked([]);
    void load(null);
  }, [load]);

  const head = (
    <div className="rv-head">
      <div className="rv-head-row">
        <strong>Look-alikes</strong>
        {seg}
      </div>
      <div className="rv-why">Photos that look like the one selected in the grid, whatever their dates: a WhatsApp copy, a print scan, a copy with a wrong date.</div>
    </div>
  );
  const aside = (
    <aside className="rv-panel similar-detail" aria-label="Searching from">
      {photoId === null ? (
        <p className="muted">No photo is selected.</p>
      ) : (
        <>
          <strong>Searching from</strong>
          {photoStore.get(photoId) && (
            <div className="thumb-btn">
              <Thumb photo={photoStore.get(photoId)!} size="medium" alt={photoStore.get(photoId)!.file_name} />
            </div>
          )}
        </>
      )}
    </aside>
  );
  if (photoId === null)
    return (
      <>
        <section className="rv-middle similar-list" aria-label="Look-alikes">
          {head}
          <p className="muted">Select a photo in the grid first; this finds the photos that look like it.</p>
        </section>
        {aside}
      </>
    );
  return (
    <>
    <section className="rv-middle similar-list" aria-label="Look-alikes">
      {head}
      <div className="row-gap">
        <span className="muted">Look in</span>
        <div className="seg">
          <button className={scope === "time_window" ? "on" : ""} onClick={() => setScope("time_window")}>
            Shots taken around the same time
          </button>
          <button className={scope === "whole_library" ? "on" : ""} onClick={() => setScope("whole_library")}>
            The whole library, any date
          </button>
        </div>
      </div>
      {found === null ? (
        <p className="muted">Searching…</p>
      ) : found.length === 0 ? (
        filter ? (
          <p className="muted">Nothing the filter finds looks like this photo. Take a rule off the filter bar to see more.</p>
        ) : (
        <p className="muted">Nothing looks like this photo{scope === "time_window" ? " among the shots taken around it" : ""}. A photo the app has not compared yet finds nothing until Find similar photos has run (Utilities).</p>
        )
      ) : (
        <>
          <div className="row-gap similar-tick-bar">
            <span className="muted">
              {ticked.length ? `${ticked.length} ticked, with the photo you started from.` : "Tick the photos that belong with the one you started from."}
            </span>
            <button className="btn" onClick={() => (ticked.length ? onCompareIds?.(chosenIds) : notify("Tick one or more photos first.", "info"))}>
              Compare side by side
            </button>
            <button className="btn primary" onClick={() => (ticked.length ? void stackThese() : notify("Tick one or more photos first.", "info"))}>
              Stack these
            </button>
          </div>
          <div className="similar-strip wrap">
            {found.map((s) => (
              <figure key={s.photo.photo_id} className={`similar-thumb${ticked.includes(s.photo.photo_id) ? " ticked" : ""}`}>
                <button className="thumb-btn" onClick={() => onOpenLarge(found.map((x) => x.photo.photo_id), s.photo.photo_id)}>
                  <Thumb photo={s.photo} size="small" alt={s.photo.file_name} />
                </button>
                <label className="similar-tick">
                  <input type="checkbox" checked={ticked.includes(s.photo.photo_id)} onChange={() => tick(s.photo.photo_id)} aria-label={`Tick ${s.photo.file_name}`} />
                  Tick
                </label>
                <Facts photo={s.photo} facts={s.facts} bits={s.closeness_bits} />
                <span className="similar-why">{s.why_not_stacked ? `Why not stacked? ${s.why_not_stacked}` : "In a stack with it already."}</span>
              </figure>
            ))}
          </div>
        </>
      )}
      {cursor && (
        <button className="btn" onClick={() => void load(cursor)}>
          Show more
        </button>
      )}
    </section>
    {aside}
    </>
  );
}
