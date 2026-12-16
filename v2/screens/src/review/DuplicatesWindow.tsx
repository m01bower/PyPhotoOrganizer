/**
 * Duplicates (Spec 7, Settling duplicates together): copies of the same picture under the
 * duplicate rules. Groups with nothing to choose are ticked and settled with one button: each keeps
 * the copy the rules choose, fills in the blanks and sends the other copies to Trash; any group can
 * be unticked first, and one Undo brings everything back. Groups where something really differs
 * open one at a time in compare. Nothing is settled at import or by itself.
 *
 * The Rules button opens the duplicate rules on the right. Keys: Enter compares the first group
 * that needs you, Space shows the focused group large, Esc closes.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call, photoImage } from "../api/client";
import type { DuplicateGroupSummary, SettlePreview } from "../api/types";
import { jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { DuplicateRulesPanel } from "./DuplicateRules";
import { differWords, fillWords, keepWords, plural } from "./words";
import "./review.css";
import { BackToPhotos } from "../components/BackToPhotos";

interface Props {
  startWithRules?: boolean;
  onClose: () => void;
  onCompare: (groupId: number) => void;
  onOpenLarge: (ids: number[], start: number) => void;
  /** Groups were settled or brought back: Photo Review reloads its grid. */
  onChanged: () => void;
  /** Bumped by Photo Review after a compare finishes, to reload the list. */
  refreshToken?: number;
}

/** Every open duplicate group under the current rules, all pages. */
export async function allGroups(): Promise<DuplicateGroupSummary[]> {
  const out: DuplicateGroupSummary[] = [];
  let cursor: string | null = null;
  do {
    const page: { items: DuplicateGroupSummary[]; next_cursor: string } = await call("merge/list_duplicate_groups", { cursor, page_size: 500 });
    out.push(...page.items);
    cursor = page.next_cursor || null;
  } while (cursor && out.length < 20_000);
  return out;
}

export function DuplicatesWindow({ startWithRules = false, onClose, onCompare, onOpenLarge, onChanged, refreshToken = 0 }: Props) {
  const { notify, fail } = useNotices();
  const [groups, setGroups] = useState<DuplicateGroupSummary[] | null>(null);
  const [unticked, setUnticked] = useState<Set<number>>(new Set());
  const [preview, setPreview] = useState<SettlePreview | null>(null);
  const [rules, setRules] = useState(startWithRules);
  const [focus, setFocus] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState(0);

  useEffect(() => {
    let live = true;
    allGroups()
      .then((g) => live && setGroups(g))
      .catch((e) => {
        if (!live) return;
        setGroups([]);
        fail(e, "Listing the duplicates");
      });
    return () => {
      live = false;
    };
  }, [token, refreshToken, fail]);

  const easy = useMemo(() => (groups ?? []).filter((g) => g.list_kind === "nothing_to_choose"), [groups]);
  const hard = useMemo(() => (groups ?? []).filter((g) => g.list_kind === "needs_operator"), [groups]);
  const ticked = useMemo(() => easy.filter((g) => !unticked.has(g.group_id)).map((g) => g.group_id), [easy, unticked]);
  const tickedKey = ticked.join(",");

  useEffect(() => {
    setPreview(null);
    if (!ticked.length) return;
    let live = true;
    call("merge/preview_settle_duplicates", { group_ids: ticked })
      .then((p) => live && setPreview(p))
      .catch((e) => live && fail(e, "Working out what settling does"));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tickedKey, fail]);

  const settle = useCallback(async () => {
    if (busy) return;
    if (!ticked.length) {
      notify(easy.length ? "Every group is unticked. Tick the groups to settle together." : "No groups can be settled together right now.", "info");
      return;
    }
    setBusy(true);
    try {
      const end = await waitForJob(await call("merge/start_settle_duplicates", { group_ids: ticked }));
      const r = (end.result ?? {}) as { changed?: number; merge_id?: number; copies_deleted?: number };
      if (end.state !== "succeeded") {
        notify(`Settling stopped: ${jobFailures(end)[0] ?? end.state}`, "warn");
      } else {
        const failed = jobFailures(end);
        const words = `${plural(r.changed ?? 0, "group")} settled, ${plural(r.copies_deleted ?? 0, "copy", "copies")} moved to Trash${failed.length ? `; ${failed.length} could not: ${failed[0]}` : ""}`;
        const mergeId = r.merge_id;
        notify(words, failed.length ? "warn" : "done", mergeId === undefined ? undefined : {
          label: "Undo",
          run: () =>
            void call("merge/undo_merge", { merge_id: mergeId })
              .then((u) => {
                notify(`${plural(u.changed, "photo")} brought back`, "info");
                onChanged();
                setToken((t) => t + 1);
              })
              .catch((e) => fail(e, "Undo")),
        });
      }
      setUnticked(new Set());
      onChanged();
      setToken((t) => t + 1);
    } catch (e) {
      fail(e, "Settling the duplicates");
    } finally {
      setBusy(false);
    }
  }, [busy, ticked, easy.length, notify, fail, onChanged]);

  const compareFirst = useCallback(() => {
    const first = hard[0] ?? easy[0];
    if (!first) {
      notify("There are no duplicates to compare.", "info");
      return;
    }
    onCompare(first.group_id);
  }, [hard, easy, onCompare, notify]);

  const openLarge = useCallback(() => {
    const g = (groups ?? []).find((x) => x.group_id === focus) ?? hard[0] ?? easy[0];
    if (!g) {
      notify("There are no duplicates to show.", "info");
      return;
    }
    onOpenLarge(g.photos.map((p) => p.photo_id), g.kept_photo_id);
  }, [groups, focus, hard, easy, onOpenLarge, notify]);

  const keyState = useRef({ compareFirst, openLarge, onClose });
  keyState.current = { compareFirst, openLarge, onClose };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (document.querySelector(".large-view, .compare-view, .modal-back")) return;
      const t = e.target as HTMLElement | null;
      e.stopPropagation(); // Photo Review's grid keys wait while Duplicates is open
      if (t && (t.tagName === "INPUT" || t.tagName === "SELECT") && e.key !== "Escape") return;
      const st = keyState.current;
      let handled = true;
      if (e.ctrlKey || e.metaKey || e.altKey) handled = false;
      else if (e.key === "Escape") st.onClose();
      else if (e.key === "Enter") st.compareFirst();
      else if (e.key === " ") st.openLarge();
      else handled = false;
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  const photoCount = (groups ?? []).reduce((s, g) => s + g.photos.length, 0);

  const card = (g: DuplicateGroupSummary, withTick: boolean) => (
    <div key={g.group_id} className={`dp-card${focus === g.group_id ? " focused" : ""}`} onClick={() => setFocus(g.group_id)}>
      {withTick && (
        <input
          type="checkbox"
          aria-label={`Settle ${g.photos[0]?.file_name ?? "this group"}`}
          checked={!unticked.has(g.group_id)}
          onChange={(e) =>
            setUnticked((s) => {
              const next = new Set(s);
              if (e.target.checked) next.delete(g.group_id);
              else next.add(g.group_id);
              return next;
            })
          }
        />
      )}
      {g.photos.slice(0, 3).map((p) => (
        <span key={p.photo_id} className={`dp-photo${withTick ? (p.photo_id === g.kept_photo_id ? " kept" : " trash") : ""}`}>
          <img alt={p.file_name} src={photoImage(p, "small")} onDoubleClick={() => onOpenLarge(g.photos.map((x) => x.photo_id), p.photo_id)} />
        </span>
      ))}
      <span className="words">
        <span>
          <strong>{g.photos.find((p) => p.photo_id === g.kept_photo_id)?.file_name ?? g.photos[0]?.file_name}</strong>{" "}
          <span className="muted">{withTick ? keepWords(g) : differWords(g.differences)}</span>
        </span>
        <span className="muted">{withTick ? fillWords(g) : "Needs your choice"}</span>
      </span>
      <button className="btn" onClick={() => onCompare(g.group_id)}>
        Compare
      </button>
    </div>
  );

  return (
    <div className="rv-window" role="dialog" aria-label="Duplicates">
      <header className="rv-top">
        <BackToPhotos onBack={onClose} escHint />
        <strong>Duplicates</strong>
        <span className="muted">{groups ? `${plural(photoCount, "photo")} in ${plural(groups.length, "group")}` : "Loading…"}</span>
        <span className="spacer" />
        <span className="keys">
          <span><span className="kbd">Enter</span> Compare</span>
          <span><span className="kbd">Space</span> Full view</span>
        </span>
        <button className="btn" onClick={() => setRules((r) => !r)}>
          Rules
        </button>
        <button className="btn ghost" aria-label="Close" onClick={onClose}>
          ×
        </button>
      </header>
      <div className="rv-main two">
        <section className="rv-middle" aria-label="Duplicate groups">
          <span className="muted">Copies of the same picture. Where there is nothing to choose between, all the groups can be settled together.</span>
          {groups && !groups.length && (
            <p className="rv-empty">No duplicates to settle. Copies found at import were already kept once; the rules on the right decide what else counts as the same picture.</p>
          )}
          {easy.length > 0 && (
            <>
              <div className="dp-section">
                <span>{plural(easy.length, "group")} with nothing to choose</span>
                <button className="link" onClick={() => setUnticked(unticked.size ? new Set() : new Set(easy.map((g) => g.group_id)))}>
                  {unticked.size ? "Tick all" : "Untick all"}
                </button>
              </div>
              <div className="dp-cards">{easy.map((g) => card(g, true))}</div>
            </>
          )}
          {hard.length > 0 && (
            <>
              <div className="dp-section">
                <span>{plural(hard.length, "group")} need{hard.length === 1 ? "s" : ""} you</span>
              </div>
              <div className="dp-cards">{hard.map((g) => card(g, false))}</div>
            </>
          )}
        </section>
        <aside className="rv-panel" aria-label="Settle">
          {rules ? (
            <DuplicateRulesPanel
              onDone={() => setRules(false)}
              onSaved={() => {
                setUnticked(new Set());
                setToken((t) => t + 1);
              }}
            />
          ) : (
            <>
              <div className="rv-box">
                <div className="title">{plural(ticked.length, "group")} can be settled together</div>
                <span className="muted">The copies in each group agree, or only have blanks to fill. Untick any group you want to look at yourself.</span>
                {preview && (
                  <div className="rv-facts">
                    <span className="muted">Kept</span>
                    <span>{plural(preview.photos_kept, "photo")}, the best copy of each</span>
                    <span className="muted">Filled in</span>
                    <span>{plural(preview.blanks_filled, "blank detail")}, from the other copies</span>
                    <span className="muted">Came from</span>
                    <span>{plural(preview.folders_added, "folder")} added to the kept photos</span>
                    <span className="muted">To Trash</span>
                    <span>{plural(preview.copies_deleted, "copy", "copies")}</span>
                  </div>
                )}
                <button className="btn primary wide" onClick={() => void settle()}>
                  {busy ? "Settling…" : `Settle ${plural(ticked.length, "group")}`}
                </button>
                <span className="muted">One Undo brings everything back.</span>
              </div>
              <div className={`rv-box${hard.length ? " amber" : ""}`}>
                <div className="title">{plural(hard.length, "group")} need{hard.length === 1 ? "s" : ""} you</div>
                {hard.length ? (
                  <div className="rv-facts">
                    {hard.slice(0, 8).map((g) => (
                      <FactPair key={g.group_id} name={g.photos[0]?.file_name ?? `Group ${g.group_id}`} what={g.differences.length ? `${g.differences.join(", ")} differ${g.differences.length === 1 ? "s" : ""}` : "Needs your choice"} />
                    ))}
                  </div>
                ) : (
                  <span className="muted">Nothing differs in any group.</span>
                )}
                <button className="btn wide" onClick={compareFirst}>
                  {hard.length ? `Compare the first of ${hard.length}` : "Compare"}
                </button>
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

function FactPair({ name, what }: { name: string; what: string }) {
  return (
    <>
      <span>{name}</span>
      <span className="muted">{what}</span>
    </>
  );
}
