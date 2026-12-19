/**
 * Expand all and Collapse all (CC-071): at the top of every grouped photo list (Photos and Albums), for
 * every group level at once. `choice` adds the view's "When opened" choice beside them (an album's list).
 */
import { ChevronsDownUp, ChevronsUpDown } from "lucide-react";
import type { GroupFolds, GroupsOpen } from "../state/useGroupFolds";

export function GroupFoldButtons({ folds, withChoice = false }: { folds: GroupFolds; withChoice?: boolean }) {
  return (
    <div className="group-folds" role="group" aria-label="Groups">
      <button className={`btn ghost${folds.allOpen ? " on" : ""}`} onClick={folds.expandAll} title="Open every group">
        <ChevronsUpDown size={15} aria-hidden="true" /> Expand all
      </button>
      <button className={`btn ghost${folds.allClosed ? " on" : ""}`} onClick={folds.collapseAll} title="Close every group, to see just the headings">
        <ChevronsDownUp size={15} aria-hidden="true" /> Collapse all
      </button>
      {withChoice && (
        <label className="group-choice">
          <span className="muted">When opened</span>
          <select className="input" value={folds.choice} onChange={(e) => folds.setChoice(e.target.value as GroupsOpen)} aria-label="Groups when opened">
            <option value="expanded">Expanded</option>
            <option value="collapsed">Collapsed</option>
          </select>
        </label>
      )}
    </div>
  );
}
