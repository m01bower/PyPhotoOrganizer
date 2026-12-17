/**
 * The frame of Needs review and Duplicates (Spec 7 boards ReviewFolders to DuplicateRules): they
 * open in Photo Review's own layout, not as a window of their own. The sidebar stays on the left
 * (its Needs review lists choose what is shown), a tab such as "Needs review: Problems" sits where
 * Photo Review's tabs are, the groups take the middle and the decision takes the details column.
 * "← Back to photos", the tab's × and Esc all go back to the photos.
 */
import type { ReactNode } from "react";
import { X } from "lucide-react";
import { BackToPhotos } from "../components/BackToPhotos";
import "./review.css";

interface Props {
  /** The window's name for screen readers: "Needs review" or "Duplicates". */
  label: string;
  /** The tab's words: "Needs review: Problems". */
  tab: string;
  onClose: () => void;
  /** The heading row: title and counts on the left, keys on the right. */
  head: ReactNode;
  /** The line under the heading that says what the list is. */
  why?: ReactNode;
  /** The groups (the middle). */
  children: ReactNode;
  /** The decision (the right-hand column, where Photo Review's details panel is). */
  aside: ReactNode;
  asideLabel: string;
}

export function ReviewPane({ label, tab, onClose, head, why, children, aside, asideLabel }: Props) {
  return (
    <div className="rv-pane" role="dialog" aria-label={label}>
      <div className="tabs rv-tabs" role="tablist" aria-label="Tabs">
        <BackToPhotos onBack={onClose} escHint />
        <div className="tab active">
          <span role="tab" aria-selected="true" className="tab-btn">
            {tab}
          </span>
          <button className="tab-x" aria-label="Close" title={`Close ${tab}`} onClick={onClose}>
            <X size={13} aria-hidden="true" />
          </button>
        </div>
      </div>
      <div className="rv-body">
        <section className="rv-middle" aria-label={label === "Duplicates" ? "Duplicate groups" : "Groups"}>
          <div className="rv-head">
            <div className="rv-head-row">{head}</div>
            {why && <div className="rv-why">{why}</div>}
          </div>
          {children}
        </section>
        <aside className="rv-panel" aria-label={asideLabel}>
          {aside}
        </aside>
      </div>
    </div>
  );
}

/** A key and what it does, as in the boards' heading row: [Enter] Accept. */
export function KeyHint({ keys, children }: { keys: ReactNode[]; children: ReactNode }) {
  return (
    <span className="rv-key">
      {keys.map((k, i) => (
        <span key={i} className="kbd">
          {k}
        </span>
      ))}{" "}
      {children}
    </span>
  );
}
