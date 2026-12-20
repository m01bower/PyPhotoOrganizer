/**
 * Trash: one window with two ways in (D-46; Spec 7, Delete marked photos; boards DeleteMarked and
 * DeleteVault). "We really should not be 2 ways. Just one screen two ways to get to it is fine."
 *
 * Section 1, "Marked to delete" (MarkedSection): the photos with the red X, not deleted yet.
 * Section 2, "In the delete vault" (VaultSection): what Delete moved, to restore or erase.
 * The Delete key, right-click and Ctrl+Delete open it at section 1; the sidebar's
 * Review › Trash › Delete vault opens it at section 2. Both sections are always there.
 *
 * Every action stays within reach without scrolling ("the button to remove the new ones is way
 * down"): one action bar is pinned at the bottom of the window, outside the scrolling list, and shows
 * the actions of the section the operator is in: the one scrolled into view, or the last one clicked.
 * A two-part switch on the left of the bar jumps between the sections. The on-screen confirmations
 * (erase, forget, empty, where deleted photos go) sit right above the bar, never scrolled away. Each
 * section's header sticks at the top while it scrolls. The section not opened at is collapsed to its
 * first rows when long, with "Show all N". Ctrl+Delete deletes the marked photos from anywhere.
 *
 * After any action both sections load again from the engine (one shared token), so the window
 * shows exactly what closing and opening it again would show. After Delete the window stays open
 * and section 2 comes into view, where the photos now are.
 */
import { useLibraryChanges } from "../state/changes";
import { useCallback, useEffect, useRef, useState } from "react";
import { Modal } from "../components/Dialogs";
import { MarkedSection } from "./MarkedSection";
import { VaultSection } from "./VaultSection";

export type TrashStart = "marked" | "vault";

export const TRASH_LINE =
  "Delete moves photos to the delete vault. You can bring them back from there until you erase them. Erasing removes the file for good but keeps a record.";

export function Trash({ start, offerIds, onClose, onChanged }: {
  /** Which section to show first. */
  start: TrashStart;
  /** Selected photos to offer when nothing has the red X (the Delete key); empty otherwise. */
  offerIds: number[];
  onClose: () => void;
  /** Photos were marked, moved, brought back, erased or forgotten: the grid reloads. */
  onChanged: () => void;
}) {
  /** Counts the loads of both lists; keepTicks: something changed elsewhere, so what you ticked here stays. */
  const [{ token, keepTicks }, setLoad] = useState({ token: 0, keepTicks: false });
  /** The section whose actions the pinned bar shows. */
  const [active, setActive] = useState<TrashStart>(start);
  const [counts, setCounts] = useState<{ marked: number | null; vault: number | null }>({ marked: null, vault: null });
  /** Where the sections put their actions (the pinned bar) and their confirmations (right above it). */
  const [barSlot, setBarSlot] = useState<HTMLDivElement | null>(null);
  const [askSlot, setAskSlot] = useState<HTMLDivElement | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const markedPart = useRef<HTMLDivElement>(null);
  const vaultPart = useRef<HTMLDivElement>(null);
  /** Bring "In the delete vault" into view once both lists have loaded (the marked photos above it
   *  would push it down if they came in after the jump). */
  const wantVault = useRef(start === "vault");
  const loaded = useRef({ marked: false, vault: false });
  /** A scroll the window made itself: the section it went to stays the one in the bar. */
  const jumping = useRef(false);

  const handled = useLibraryChanges(["photos", "marks"], () => setLoad((l) => ({ token: l.token + 1, keepTicks: true })));
  const changed = useCallback(() => {
    setLoad((l) => ({ token: l.token + 1, keepTicks: false }));
    onChanged();
    handled();
  }, [onChanged, handled]);

  const jump = useCallback((to: TrashStart) => {
    setActive(to);
    const el = (to === "vault" ? vaultPart : markedPart).current;
    if (!el?.scrollIntoView) return;
    jumping.current = true;
    el.scrollIntoView({ block: "start" });
    setTimeout(() => (jumping.current = false), 400);
  }, []);

  const showVault = useCallback(() => {
    wantVault.current = true;
    loaded.current = { marked: false, vault: false };     // both load again after the move
    setActive("vault");
  }, []);
  const sectionLoaded = useCallback(
    (which: TrashStart) => {
      loaded.current[which] = true;
      if (!wantVault.current || !loaded.current.marked || !loaded.current.vault) return;
      wantVault.current = false;
      requestAnimationFrame(() => jump("vault"));
    },
    [jump],
  );
  const markedLoaded = useCallback(() => sectionLoaded("marked"), [sectionLoaded]);
  const vaultLoaded = useCallback(() => sectionLoaded("vault"), [sectionLoaded]);

  // The section that fills more of the visible list is the one the bar acts on.
  useEffect(() => {
    const body = top.current?.closest(".modal-body");
    if (!body) return;
    const seen = (el: HTMLElement | null, view: DOMRect) => {
      if (!el) return 0;
      const r = el.getBoundingClientRect();
      return Math.max(0, Math.min(r.bottom, view.bottom) - Math.max(r.top, view.top));
    };
    const scrolled = () => {
      if (jumping.current) return;
      const view = body.getBoundingClientRect();
      const m = seen(markedPart.current, view);
      const v = seen(vaultPart.current, view);
      if (m !== v) setActive(v > m ? "vault" : "marked");
    };
    body.addEventListener("scroll", scrolled, { passive: true });
    return () => body.removeEventListener("scroll", scrolled);
  }, []);

  const markedCount = useCallback((n: number | null) => setCounts((c) => (c.marked === n ? c : { ...c, marked: n })), []);
  const vaultCount = useCallback((n: number | null) => setCounts((c) => (c.vault === n ? c : { ...c, vault: n })), []);

  const part = (which: TrashStart, label: string, n: number | null) => (
    <button className={`dl-switch-part${active === which ? " on" : ""}`} aria-pressed={active === which} onClick={() => jump(which)}>
      {label}
      {n !== null && <span className="dl-switch-count"> · {n.toLocaleString()}</span>}
    </button>
  );

  const foot = (
    <div className="dl-pinned">
      <div ref={setAskSlot} className="dl-ask-slot" />
      <div className="dl-bar" role="region" aria-label="Buttons for the section in view">
        <div className="dl-switch" role="group" aria-label="Which section the buttons act on">
          {part("marked", "Marked to delete", counts.marked)}
          {part("vault", "In the vault", counts.vault)}
        </div>
        <div ref={setBarSlot} className="dl-bar-actions" />
      </div>
    </div>
  );

  return (
    <Modal title="Trash" onClose={onClose} className="dl-window" back foot={foot}>
      <p ref={top} className="dl-explain">
        {TRASH_LINE}
      </p>
      <div ref={markedPart} className="dl-anchor" onClickCapture={() => setActive("marked")}>
        <MarkedSection
          offerIds={offerIds}
          token={token}
          keepTicks={keepTicks}
          onChanged={changed}
          onMoved={showVault}
          onLoaded={markedLoaded}
          collapsed={start === "vault"}
          bar={active === "marked" ? barSlot : null}
          ask={askSlot}
          onCount={markedCount}
        />
      </div>
      <div ref={vaultPart} className="dl-anchor" onClickCapture={() => setActive("vault")}>
        <VaultSection
          token={token}
          keepTicks={keepTicks}
          onChanged={changed}
          onLoaded={vaultLoaded}
          collapsed={start === "marked"}
          bar={active === "vault" ? barSlot : null}
          ask={askSlot}
          onCount={vaultCount}
        />
      </div>
    </Modal>
  );
}
