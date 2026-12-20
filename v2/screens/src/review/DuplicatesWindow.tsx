/**
 * Duplicates (Spec 7, Settling duplicates together): copies of the same picture under the
 * duplicate rules. Groups with nothing to choose are ticked and settled with one button: each keeps
 * the copy the rules choose, fills in the blanks and sends the other copies to Trash; any group can
 * be unticked first, and one Undo brings everything back. Groups where something really differs
 * open one at a time in compare. Nothing is settled at import or by itself.
 *
 * It opens in Photo Review's layout (ReviewPane), as the sidebar's Needs review › Duplicates. The
 * Rules button opens the duplicate rules in the right-hand column. Keys: Enter compares the first
 * group that needs you, Space shows the focused group large, Esc goes back to the photos.
 */
import { useLibraryVersion } from "../state/changes";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call } from "../api/client";
import { Thumb } from "../components/Thumb";
import type { DuplicateGroupSummary, SettlePreview } from "../api/types";
import { jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { DuplicateRulesPanel } from "./DuplicateRules";
import { differWords, fillWords, keepWords, plural, tabWords } from "./words";
import { KeyHint, ReviewPane } from "./ReviewPane";
import { RedX } from "../components/PhotoCell";
import { Filter, Images } from "lucide-react";
import { EmptyState, runMenu, useLibraryCount } from "./EmptyState";
import "./review.css";
import { windowOver } from "../state/keyScope";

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
            call("merge/undo_merge", { merge_id: mergeId })
              .then((u) => {
                onChanged();
                setToken((t) => t + 1);
                return `${plural(u.changed, "photo")} brought back`;
              }),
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
      if (windowOver('.rv-pane[aria-label="Duplicates"]')) return;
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

  const card = (g: DuplicateGroupSummary, withTick: boolean) => {
    const largest = g.keep_rule === "largest";
    return (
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
        {g.photos.slice(0, 3).map((p) => {
          const trash = withTick && p.photo_id !== g.kept_photo_id;
          return (
            <span key={p.photo_id} className={`dp-photo${withTick ? (trash ? " trash" : " kept") : ""}`} title={withTick ? (trash ? "Goes to Trash" : "Kept") : undefined}>
              <Thumb photo={p} size="small" alt={p.file_name} onDoubleClick={() => onOpenLarge(g.photos.map((x) => x.photo_id), p.photo_id)} />
              {trash && <RedX />}
            </span>
          );
        })}
        <span className="words">
          <span>
            <strong>{g.photos.find((p) => p.photo_id === g.kept_photo_id)?.file_name ?? g.photos[0]?.file_name}</strong>{" "}
            <span className="muted">{withTick ? (largest ? keepWords(g) : "Same size") : differWords(g.differences)}</span>
          </span>
          <span className="muted">{withTick ? (largest ? fillWords(g) : keepWords(g).replace(/^Same size\. /, "")) : "Needs your choice"}</span>
        </span>
        <button className="btn" onClick={() => onCompare(g.group_id)}>
          Compare
        </button>
      </div>
    );
  };

  return (
    <ReviewPane
      label="Duplicates"
      tab={tabWords({ kind: "duplicates" })}
      onClose={onClose}
      head={
        <>
          <strong className="rv-title">Duplicates</strong>
          <span className="muted">{groups ? `${plural(photoCount, "photo")} in ${plural(groups.length, "group")}` : "Loading…"}</span>
          <span className="spacer" />
          <KeyHint keys={["Enter"]}>Compare</KeyHint>
          <KeyHint keys={["Space"]}>Full view</KeyHint>
          <button className={`btn${rules ? " on" : ""}`} aria-pressed={rules} onClick={() => setRules((r) => !r)}>
            <Filter size={13} aria-hidden="true" /> Rules
          </button>
        </>
      }
      why="Copies of the same picture. Where there is nothing to choose between, all the groups can be settled together."
      asideLabel="Settle"
      aside={
        rules ? (
          <DuplicateRulesPanel
            onDone={() => setRules(false)}
            onSaved={() => {
              setUnticked(new Set());
              setToken((t) => t + 1);
            }}
          />
        ) : groups && !groups.length ? (
          <div className="empty-aside">Nothing to settle</div>
        ) : (
          <>
            <div className="rv-box dp-settle">
              <div className="title">{plural(ticked.length, "group")} can be settled together</div>
              <span className="rv-why-text">The copies in each group agree, or only have blanks to fill. Untick any group you want to look at yourself.</span>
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
              <span className="rv-why-text">One Undo brings everything back.</span>
            </div>
            <div className={`rv-box${hard.length ? " amber" : ""}`}>
              <div className="dp-panel-head">
                {plural(hard.length, "group")} need{hard.length === 1 ? "s" : ""} you
              </div>
              {hard.length ? (
                <div className="rv-facts">
                  {hard.slice(0, 8).map((g) => (
                    <FactPair key={g.group_id} name={g.photos[0]?.file_name ?? `Group ${g.group_id}`} what={g.differences.length ? `${capital(g.differences.join(", "))} differ${g.differences.length === 1 ? "s" : ""}` : "Needs your choice"} />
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
        )
      }
    >
      {groups && !groups.length && <NoDuplicates onRules={() => setRules(true)} />}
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
            <span>
              {plural(hard.length, "group")} need{hard.length === 1 ? "s" : ""} you
            </span>
          </div>
          <div className="dp-cards">{hard.map((g) => card(g, false))}</div>
        </>
      )}
    </ReviewPane>
  );
}

function capital(s: string): string {
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

function FactPair({ name, what }: { name: string; what: string }) {
  return (
    <>
      <span>{name}</span>
      <span className="muted">{what}</span>
    </>
  );
}

/** No duplicate groups: no photos yet, or nothing left, with how many copies the imports left out. */
function NoDuplicates({ onRules }: { onRules: () => void }) {
  const library = useLibraryCount();
  const [leftOut, setLeftOut] = useState<number | null>(null);
  const version = useLibraryVersion("photos");
  useEffect(() => {
    let live = true;
    call("imports/list_import_sessions", { page_size: 200 })
      .then((p) => live && setLeftOut(p.items.reduce((n, x) => n + x.totals.copies_in_import + x.totals.already_in_archive, 0)))
      .catch(() => live && setLeftOut(null));
    return () => {
      live = false;
    };
  }, [version]);
  if (library === 0)
    return (
      <EmptyState
        icon={<Images size={30} strokeWidth={1.6} aria-hidden="true" />}
        title="No photos yet"
        actions={
          <button className="btn primary" onClick={() => runMenu("file.import")}>
            Import…
          </button>
        }
      >
        Import photos first. Copies of the same picture wait here, so you choose which one to keep.
      </EmptyState>
    );
  return (
    <EmptyState
      title="Nothing left to check here"
      actions={
        <>
          {leftOut ? (
            <button className="btn" onClick={() => runMenu("file.import-history")}>
              Open Import history
            </button>
          ) : null}
          <button className="btn" onClick={onRules}>
            <Filter size={13} aria-hidden="true" /> Duplicate rules
          </button>
        </>
      }
    >
      {leftOut
        ? `Your imports found ${plural(leftOut, "exact copy", "exact copies")} of photos already kept, the same file twice, and kept each picture once. Import history lists them. `
        : "No two photos are copies of the same picture. "}
      Copies saved differently, smaller or with other details, show up here under the duplicate rules.
    </EmptyState>
  );
}
