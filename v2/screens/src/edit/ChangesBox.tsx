/**
 * What you changed (boards EditView, UnderwaterPhoto): each change with its setting and its own
 * remove button, then Back to the original.
 */
import { X } from "lucide-react";

export interface ChangeLine {
  key: string;
  label: string;
  detail: string;
  remove: () => void;
}

export function ChangesBox({ changes, onBackToOriginal }: { changes: ChangeLine[]; onBackToOriginal: () => void }) {
  return (
    <div className="box">
      <div className="box-head">
        <span className="box-title ed-box-title">What you changed</span>
      </div>
      <div className="box-body ed-col">
        {changes.length === 0 && <p className="ed-hint">No changes yet.</p>}
        {changes.map((c) => (
          <div key={c.key} className="ed-change">
            <span className="ed-change-label">{c.label}</span>
            <span className="ed-change-detail">{c.detail}</span>
            <button className="ed-reset" aria-label={`Remove ${c.label}`} title={`Remove ${c.label}`} onClick={c.remove}>
              <X size={16} aria-hidden="true" />
            </button>
          </div>
        ))}
        <button className="btn wide" onClick={onBackToOriginal}>
          Back to the original
        </button>
      </div>
    </div>
  );
}
