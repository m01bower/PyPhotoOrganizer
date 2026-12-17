/**
 * The Saved filters window (Review › Saved filters…; Spec 7, Saved filters and Add to album;
 * boards FilterList, FilterSystem, FilterEdit, FilterDelete). The list on the left: system filters
 * first, locked, then the operator's own, each with its photo count and how many albums use it, with
 * Find a filter and + New. The chosen filter on the right: what it finds in words, its conditions,
 * its matches and the albums that use it.
 * - System filters cannot be changed, only copied ("Copy to change").
 * - Edit changes the conditions in place and shows, before saving, what happens to every album that
 *   uses the filter ("4 join (4 to 8)"); Save updates those albums in the background.
 * - A filter that albums use cannot be deleted: the window says which albums, so they can be changed
 *   first. One no album uses is deleted after a second click.
 */
import { Copy, Filter as FilterIcon, Lock, Plus, Search, Trash2, TriangleAlert, X } from "lucide-react";
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { ApiCallError, call } from "../api/client";
import { RULE_WORDS, SECTIONS, makeFilter, ruleValue } from "../api/filters";
import type { FiltersAlbumEffect as AlbumEffect, Filter, FilterRule, PhotoSummary, RuleKind, SavedFilter, SavedFilterInfo, Scope } from "../api/types";
import { BackToPhotos } from "../components/BackToPhotos";
import { PhotoCell } from "../components/PhotoCell";
import { RuleEditor } from "../components/RuleEditor";
import { useNotices } from "../state/notices";
import { AlbumIcon } from "./icons";
import "./albums.css";

const SHOWN = 12;
const SCOPE_NOTE: Record<Scope, string> = { parent: "Within the parent", album: "Within the whole album", archive: "The whole archive" };

interface Usage {
  album_id: number;
  path: string[];
  role: "filter" | "suggestion";
  scope: Scope | null;
  count: number;
  membership: "hand_picked" | "filter" | "none";
}

type Banner = null | { kind: "in-use" } | { kind: "confirm-delete" };

/** The filter's top-level conditions (groups are shown as one line each). */
function conditions(f: Filter): { label: string; value: string; rule?: FilterRule; index: number }[] {
  return f.root.items.map((it, index) => {
    const n = it.node;
    if (n.type === "rule") return { label: RULE_WORDS[n.kind], value: `${n.negate ? "is not " : ""}${ruleValue(n)}`, rule: n, index };
    const inner = n.items.map((x) => (x.node.type === "rule" ? `${RULE_WORDS[x.node.kind]} ${ruleValue(x.node)}` : "a group")).join(` ${n.items[1]?.join ?? "or"} `);
    return { label: n.negate ? "None of" : "One of", value: inner, index };
  });
}

function freeName(base: string, taken: Set<string>): string {
  if (!taken.has(base.toLowerCase())) return base;
  for (let i = 2; ; i++) if (!taken.has(`${base} ${i}`.toLowerCase())) return `${base} ${i}`;
}

export function SavedFiltersWindow({ onOpen, onClose }: { onOpen: (f: SavedFilterInfo) => void; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [list, setList] = useState<SavedFilterInfo[] | null>(null);
  const [counts, setCounts] = useState<Map<number, number>>(new Map());
  const [find, setFind] = useState("");
  const [chosen, setChosen] = useState<number | null>(null);
  const [token, setToken] = useState(0);

  const [saved, setSaved] = useState<SavedFilter | null>(null);
  const [usage, setUsage] = useState<Usage[] | null>(null);
  /** Edit (or New): the conditions being changed; null when only looking. */
  const [draft, setDraft] = useState<Filter | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [nameText, setNameText] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [banner, setBanner] = useState<Banner>(null);
  const [sentence, setSentence] = useState("");
  const [matches, setMatches] = useState<{ count: number; photos: PhotoSummary[] } | null>(null);
  const [effects, setEffects] = useState<AlbumEffect[] | null>(null);

  // --- the list ---------------------------------------------------------------------------
  useEffect(() => {
    let live = true;
    call("filters/list_saved_filters", { page_size: 500 })
      .then(async (p) => {
        if (!live) return;
        setList(p.items);
        setChosen((c) => c ?? p.items.find((f) => !f.is_system)?.filter_id ?? null);
        const found = await Promise.all(
          p.items.map((f) =>
            call("filters/get_saved_filter", { filter_id: f.filter_id })
              .then((s) => call("filters/preview_filter", { filter: s.filter }))
              .then((r) => [f.filter_id, r.count] as const, () => null),
          ),
        );
        if (!live) return;
        const known = new Map(found.filter((x): x is readonly [number, number] => x !== null));
        setCounts(known);
        // None of the operator's own yet: open on a list that has photos rather than an empty one.
        setChosen((c) => c ?? p.items.find((f) => (known.get(f.filter_id) ?? 0) > 0)?.filter_id ?? p.items[0]?.filter_id ?? null);
      })
      .catch((e) => {
        fail(e, "Saved filters");
        if (live) setList([]);
      });
    return () => {
      live = false;
    };
  }, [token, fail]);
  const reload = () => setToken((t) => t + 1);

  // --- the chosen filter ------------------------------------------------------------------
  const loadChosen = useCallback(async () => {
    setSaved(null);
    setUsage(null);
    if (chosen === null) return;
    try {
      const f = await call("filters/get_saved_filter", { filter_id: chosen });
      setSaved(f);
      const uses = await call("filters/list_filter_usage", { filter_id: chosen, page_size: 200 });
      const detail = await Promise.all(uses.items.map((u) => call("albums/get_album", { album_id: u.album_id }).catch(() => null)));
      setUsage(
        uses.items.map((u, i) => ({
          ...u,
          scope: detail[i]?.scope ?? null,
          count: detail[i]?.photo_count ?? 0,
          membership: detail[i]?.membership ?? (u.role === "filter" ? "filter" : "hand_picked"),
        })),
      );
    } catch (e) {
      fail(e, "Saved filter");
    }
  }, [chosen, fail]);
  useEffect(() => {
    setDraft(null);
    setIsNew(false);
    setNameText(null);
    setBanner(null);
    setAdding(false);
    void loadChosen();
  }, [loadChosen]);

  const shownFilter = draft ?? saved?.filter ?? null;
  const shownKey = JSON.stringify(shownFilter);
  // What it finds: the sentence, the count and the first photos; while editing, the albums' changes too.
  useEffect(() => {
    let live = true;
    setMatches(null);
    if (!shownFilter) return;
    const t = setTimeout(async () => {
      try {
        const [p, page] = await Promise.all([call("filters/preview_filter", { filter: shownFilter }), call("filters/list_photos", { filter: shownFilter, page_size: SHOWN })]);
        if (!live) return;
        setSentence(shownFilter.root.items.length ? p.description : "Every photo");
        setMatches({ count: p.count, photos: page.items });
      } catch (e) {
        if (live) {
          setSentence(e instanceof ApiCallError ? e.plain : "This filter cannot be read yet.");
          setMatches({ count: 0, photos: [] });
        }
      }
    }, 150);
    return () => {
      live = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownKey]);

  useEffect(() => {
    let live = true;
    setEffects(null);
    if (!draft || isNew || !saved || !usage?.some((u) => u.role === "filter")) return;
    const t = setTimeout(() => {
      call("filters/preview_update_saved_filter", { filter_id: saved.filter_id, filter: draft })
        .then((p) => live && setEffects(p.items))
        .catch(() => live && setEffects([]));
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownKey, isNew, saved, usage]);

  // --- keys: Esc cancels an edit or closes; nothing reaches Photo Review behind ---------------
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      e.stopPropagation();
      if (e.key !== "Escape" || document.querySelector(".popover")) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA")) {
        t.blur();
        return;
      }
      if (draft) cancelEdit();
      else onClose();
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  });

  // --- actions ----------------------------------------------------------------------------
  const taken = useMemo(() => new Set((list ?? []).map((f) => f.name.toLowerCase())), [list]);
  const info = list?.find((f) => f.filter_id === chosen) ?? null;

  const cancelEdit = () => {
    if (isNew) {
      setIsNew(false);
      setChosen(list?.find((f) => !f.is_system)?.filter_id ?? list?.[0]?.filter_id ?? null);
    }
    setDraft(null);
    setNameText(null);
    setAdding(false);
  };

  const startEdit = () => {
    if (!saved) return;
    if (saved.is_system) return notify("System filters come with the app and cannot be changed. Copy to change makes one of your own.");
    setBanner(null);
    setDraft(saved.filter);
  };

  const startNew = () => {
    setChosen(null);
    setSaved(null);
    setUsage([]);
    setIsNew(true);
    setBanner(null);
    setNameText(freeName("New filter", taken));
    setDraft(makeFilter());
    setAdding(true);
  };

  const copy = async () => {
    if (!saved) return;
    try {
      const c = await call("filters/create_saved_filter_copy", { filter_id: saved.filter_id, name: freeName(`${saved.name} (copy)`, taken) });
      notify(`Copied as “${c.name}”. Change it as you like.`, "done");
      reload();
      setChosen(c.filter_id);
    } catch (e) {
      fail(e, "Copy");
    }
  };

  const saveName = async () => {
    if (nameText === null || !saved || isNew) return;
    const name = nameText.trim();
    if (!name || name === saved.name) return setNameText(null);
    try {
      await call("filters/update_saved_filter", { filter_id: saved.filter_id, name });
      notify(`Renamed to “${name}”.`, "done");
      setNameText(null);
      reload();
      void loadChosen();
    } catch (e) {
      fail(e, "Rename");
    }
  };

  const save = async () => {
    if (!draft) return;
    if (!draft.root.items.length) return notify("Add at least one condition: a filter with none would hold every photo.", "warn");
    try {
      if (isNew) {
        const name = (nameText ?? "").trim();
        if (!name) return notify("Give the filter a name first.", "warn");
        const f = await call("filters/create_saved_filter", { name, filter: draft });
        notify(`Saved the filter “${f.name}”. Use it in Photo Review or in an album.`, "done");
        setIsNew(false);
        setDraft(null);
        setNameText(null);
        reload();
        setChosen(f.filter_id);
        return;
      }
      if (!saved) return;
      const r = await call("filters/update_saved_filter", { filter_id: saved.filter_id, filter: draft });
      const n = usage?.filter((u) => u.role === "filter").length ?? 0;
      notify(`Saved “${saved.name}”.${r.job_id !== null && n ? ` ${n} album${n === 1 ? " updates" : "s update"} in the background.` : ""}`, "done");
      setDraft(null);
      reload();
      void loadChosen();
    } catch (e) {
      fail(e, "Save the filter");
    }
  };

  const askDelete = () => {
    if (!saved) return;
    if (saved.is_system) return notify("System filters come with the app and cannot be deleted.");
    setBanner(usage && usage.length ? { kind: "in-use" } : { kind: "confirm-delete" });
  };

  const doDelete = async () => {
    if (!saved) return;
    try {
      await call("filters/delete_saved_filter", { filter_id: saved.filter_id });
      notify(`“${saved.name}” deleted.`, "done");
      setBanner(null);
      setChosen(null);
      reload();
    } catch (e) {
      if (e instanceof ApiCallError && e.code === "CONFLICT") setBanner({ kind: "in-use" });
      else fail(e, "Delete");
    }
  };

  const setRule = (index: number | null, kind: RuleKind, rule: FilterRule | null) => {
    if (!draft) return;
    const items = [...draft.root.items];
    if (index === null) {
      if (rule) items.push({ join: "and", node: rule });
      setAdding(false);
      setOpen(items.length - 1);
    } else if (rule === null) items.splice(index, 1);
    else items[index] = { ...items[index], node: rule };
    setDraft({ ...draft, root: { ...draft.root, items } });
    void kind;
  };

  // --- render -----------------------------------------------------------------------------
  const words = find.trim().toLowerCase();
  const system = (list ?? []).filter((f) => f.is_system && (!words || f.name.toLowerCase().includes(words)));
  const own = (list ?? []).filter((f) => !f.is_system && (!words || f.name.toLowerCase().includes(words)));
  const sysCount = (list ?? []).filter((f) => f.is_system).length;
  const ownCount = (list ?? []).length - sysCount;
  const albumsUsing = (usage ?? []).filter((u) => u.role === "filter");
  const listRow = (f: SavedFilterInfo) => (
    <li key={f.filter_id}>
      <button className={`sf-row${f.filter_id === chosen && !isNew ? " on" : ""}`} aria-current={f.filter_id === chosen} onClick={() => setChosen(f.filter_id)}>
        {f.is_system ? <Lock size={13} aria-hidden="true" /> : <FilterIcon size={13} aria-hidden="true" />}
        <span className="sf-name">{f.name}</span>
        {f.used_in_count > 0 && (
          <span className="muted small">
            {f.used_in_count} album{f.used_in_count === 1 ? "" : "s"}
          </span>
        )}
        <span className="count">{counts.get(f.filter_id)?.toLocaleString() ?? ""}</span>
      </button>
    </li>
  );
  const conds = shownFilter ? conditions(shownFilter) : [];
  const join = shownFilter?.root.items[1]?.join ?? "and";

  return (
    <div className="sf-window" role="dialog" aria-label="Saved filters">
      <div className="al-top">
        <BackToPhotos onBack={onClose} escHint />
        <FilterIcon size={15} aria-hidden="true" />
        <strong>Saved filters</strong>
        <span className="muted">
          {sysCount} system filter{sysCount === 1 ? "" : "s"} and {ownCount} of yours
        </span>
        <span className="spacer" />
        <button className="btn ghost" aria-label="Close" onClick={onClose}>
          <X size={16} />
        </button>
      </div>

      <aside className="sf-list">
        <div className="sf-tools">
          <label className="al-search">
            <Search size={14} aria-hidden="true" />
            <input className="input" aria-label="Find a filter" placeholder="Find a filter" value={find} onChange={(e) => setFind(e.target.value)} />
          </label>
          <button className="btn" onClick={startNew}>
            <Plus size={14} aria-hidden="true" /> New
          </button>
        </div>
        {list === null ? (
          <p className="muted al-pad">Loading…</p>
        ) : (
          <div className="sf-scroll">
            <div className="al-label">
              System filters <span className="sf-label-note">· come with the app, can't be changed</span>
            </div>
            <ul className="sf-rows" aria-label="System filters">
              {system.map(listRow)}
            </ul>
            <div className="al-label">Your filters</div>
            <ul className="sf-rows" aria-label="Your filters">
              {own.map(listRow)}
              {!own.length && (
                <li className="sf-none">
                  {words ? (
                    "None of yours has that name."
                  ) : (
                    <>
                      <strong>None yet</strong>
                      <span>Set a filter on Photo Review's bar, then Save, or start one here with + New.</span>
                    </>
                  )}
                </li>
              )}
            </ul>
          </div>
        )}
        <p className="muted small al-pad al-foot-note">Filters are made in Photo Review with the filter bar, then Save as filter. Here you name, change and tidy them.</p>
      </aside>

      <main className="sf-detail" aria-label="Chosen filter">
        {!saved && !isNew ? (
          <p className="muted">{list?.length === 0 ? "No saved filters yet. + New makes one." : chosen === null ? "Choose a filter on the left." : "Loading…"}</p>
        ) : (
          <>
            <div className="sf-head">
              <div className="al-col">
                {nameText !== null ? (
                  <input
                    className="input sf-title-input"
                    autoFocus
                    aria-label="Filter name"
                    value={nameText}
                    onChange={(e) => setNameText(e.target.value)}
                    onBlur={() => void saveName()}
                    onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                  />
                ) : (
                  <h2 className="sf-title">{saved?.name}</h2>
                )}
                {saved?.is_system ? (
                  <span className="muted al-row-gap">
                    <Lock size={12} aria-hidden="true" /> System filter, comes with the app
                  </span>
                ) : (
                  <span className="muted">{isNew ? "New filter, not saved yet" : "Your filter"}</span>
                )}
              </div>
              <span className="spacer" />
              {saved?.is_system ? (
                <button className="btn sf-btn" onClick={() => void copy()}>
                  <Copy size={13} aria-hidden="true" /> Copy to change
                </button>
              ) : (
                !draft &&
                saved && (
                  <>
                    <button className="btn" onClick={startEdit}>
                      Edit
                    </button>
                    <button className="btn" onClick={() => setNameText(saved.name)}>
                      Rename
                    </button>
                    <button className="btn sf-btn" onClick={() => void copy()}>
                      <Copy size={13} aria-hidden="true" /> Copy
                    </button>
                    <button className="btn" aria-label="Delete" title="Delete" onClick={askDelete}>
                      <Trash2 size={14} />
                    </button>
                  </>
                )
              )}
            </div>

            {banner?.kind === "in-use" && saved && (
              <div className="sf-banner" role="alert">
                <TriangleAlert size={16} aria-hidden="true" />
                <div className="al-col">
                  <strong>It can't be deleted while albums use it.</strong>
                  <span>
                    Used by {(usage ?? []).map((u) => u.path.join(" › ")).join(", ")}. Change those albums to another filter or to hand-picked first, or keep the
                    filter.
                  </span>
                </div>
                <span className="spacer" />
                <button className="btn" onClick={() => setBanner(null)}>
                  OK
                </button>
              </div>
            )}
            {banner?.kind === "confirm-delete" && saved && (
              <div className="sf-banner" role="alert">
                <Trash2 size={16} aria-hidden="true" />
                <div className="al-col">
                  <strong>Delete “{saved.name}”?</strong>
                  <span>No album uses it, so no photo or file changes.</span>
                </div>
                <span className="spacer" />
                <button className="btn" onClick={() => setBanner(null)}>
                  Keep it
                </button>
                <button className="btn danger" onClick={() => void doDelete()}>
                  Delete
                </button>
              </div>
            )}

            <div className="sf-sentence">{sentence || "…"}</div>

            <section className="sf-block" aria-label="Conditions">
              <div className="al-head">
                <strong>Conditions</strong>
                {draft && conds.length > 1 && <span className="muted">{join === "and" ? "all of them must match" : "any of them may match"}</span>}
              </div>
              <div className="sf-conds">
                {conds.map((c) => (
                  <Fragment key={c.index}>
                    <div className="sf-cond">
                      <span className="muted">{c.label}</span>
                      {draft && c.rule ? (
                        <button className="link sf-value" aria-expanded={open === c.index} onClick={() => setOpen(open === c.index ? null : c.index)}>
                          {c.value}
                        </button>
                      ) : (
                        <span className="sf-value">{c.value}</span>
                      )}
                      {draft && (
                        <button className="link muted" aria-label={`Remove ${c.label}`} onClick={() => c.rule && setRule(c.index, c.rule.kind, null)}>
                          <X size={13} />
                        </button>
                      )}
                    </div>
                    {draft && c.rule && open === c.index && <RuleEditor kind={c.rule.kind} rule={c.rule} onChange={(r) => setRule(c.index, c.rule!.kind, r)} />}
                  </Fragment>
                ))}
                {!conds.length && <p className="muted small">No conditions yet: it holds every photo.</p>}
              </div>
              {draft && (
                <>
                  <button className="link al-add" aria-expanded={adding} onClick={() => setAdding(!adding)}>
                    <Plus size={13} /> Add a condition
                  </button>
                  {adding && <AddCondition onAdd={(kind, rule) => setRule(null, kind, rule)} />}
                </>
              )}
            </section>

            <section className="sf-block" aria-label="Matches">
              <div className="al-head">
                <strong>Matches</strong>
                <span className="muted">{matches ? `${matches.count.toLocaleString()} photo${matches.count === 1 ? "" : "s"} in the archive` : "Counting…"}</span>
                <span className="spacer" />
                {info && !draft && (
                  <button className="link" onClick={() => onOpen(info)}>
                    Show in Photo Review
                  </button>
                )}
              </div>
              <div className="sf-matches">
                {matches?.photos.map((p) => (
                  <PhotoCell key={p.photo_id} photo={p} photoId={p.photo_id} size="small" selected={false} focused={false} showMarks={false} />
                ))}
                {matches && matches.count === 0 && <p className="sf-no-match muted">No photo matches it now.{saved?.is_system ? " Photos join this list when an import or a check finds them." : ""}</p>}
                {matches && matches.count > matches.photos.length && <div className="sf-more">+{(matches.count - matches.photos.length).toLocaleString()}</div>}
              </div>
            </section>

            {!isNew && (
              <section className="sf-block" aria-label={draft ? "If you save" : "Albums that use it"}>
                <div className="al-head">
                  <strong>{draft ? "If you save" : "Albums that use it"}</strong>
                  <span className="muted">
                    {usage === null
                      ? "…"
                      : usage.length
                        ? `Used in ${usage.length} album${usage.length === 1 ? "" : "s"}`
                        : "Not used by any album"}
                  </span>
                </div>
                {usage && !usage.length && <p>It is only used in Photo Review. Changing it moves no photo in or out of an album.</p>}
                {(usage ?? []).map((u) => {
                  const fx = effects?.find((e) => e.album_id === u.album_id);
                  return (
                    <div key={`${u.album_id}-${u.role}`} className="sf-use">
                      <AlbumIcon membership={u.membership} />
                      <div className="al-col">
                        <span>{u.path.join(" › ")}</span>
                        <span className="muted small">{u.role === "suggestion" ? "Suggests photos to add" : u.scope ? SCOPE_NOTE[u.scope] : ""}</span>
                      </div>
                      <span className="spacer" />
                      {draft && u.role === "filter" ? (
                        <span className={fx && (fx.join || fx.leave) ? "al-amber" : "muted"}>
                          {effects === null ? "…" : fx && (fx.join || fx.leave) ? effectWords(fx) : "no change"}
                        </span>
                      ) : (
                        <span className="muted">
                          {u.count.toLocaleString()} photo{u.count === 1 ? "" : "s"} now
                        </span>
                      )}
                    </div>
                  );
                })}
              </section>
            )}

            {draft && (
              <div className="sf-foot">
                <span>
                  <span className="al-amber">Not saved yet.</span>{" "}
                  {albumsUsing.length ? "Albums above update in the background when you save; Undo in the album history can reverse it." : "Save keeps it under its name."}
                </span>
                <span className="spacer" />
                <button className="btn" onClick={cancelEdit}>
                  Cancel
                </button>
                <button className="btn primary" onClick={() => void save()}>
                  {isNew ? "Save filter" : albumsUsing.length ? `Save and update ${albumsUsing.length} album${albumsUsing.length === 1 ? "" : "s"}` : "Save"}
                </button>
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}

/** "4 join (4 to 8)", "2 leave (6 to 4)". */
export function effectWords(e: AlbumEffect): string {
  const parts = [e.join ? `${e.join} join` : "", e.leave ? `${e.leave} leave` : ""].filter(Boolean);
  return `${parts.join(", ")} (${e.before} to ${e.after})`;
}

/** + Add a condition: the filter window's sections; a line opens its controls. */
function AddCondition({ onAdd }: { onAdd: (kind: RuleKind, rule: FilterRule | null) => void }) {
  const [kind, setKind] = useState<RuleKind | null>(null);
  return (
    <div className="al-level-menu" aria-label="Conditions to add">
      {SECTIONS.map((s) => (
        <div key={s.key} className="al-level-group">
          <span className="al-label">{s.title}</span>
          {s.kinds.map((k) => (
            <button key={k} className={`al-chip${kind === k ? " on" : ""}`} aria-pressed={kind === k} onClick={() => setKind(k)}>
              {RULE_WORDS[k]}
            </button>
          ))}
        </div>
      ))}
      {kind && <RuleEditor key={kind} kind={kind} rule={undefined} onChange={(r) => r && onAdd(kind, r)} />}
    </div>
  );
}
