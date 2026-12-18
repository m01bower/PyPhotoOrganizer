/**
 * One slider of the edit screens: a label, its value in words, × to put it back, and the range.
 * Moving it changes the picture at once (onMove); letting go saves it (onSave).
 */
import { useRef } from "react";
import { X } from "lucide-react";

interface Props {
  label: string;
  hint?: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  standard: number;
  words: (v: number) => string;
  onMove: (v: number) => void;
  onSave: (v: number) => void;
}

export function Slider({ label, hint, value, min, max, step = 1, standard, words, onMove, onSave }: Props) {
  const current = useRef(value);
  current.current = value;
  const save = () => onSave(current.current);
  return (
    <div className="ed-slider">
      <div className="ed-slider-head">
        <span>{label}</span>
        {value !== standard && (
          <button
            className="ed-reset"
            title={`Put ${label.toLowerCase()} back to ${words(standard)}`}
            aria-label={`Put ${label.toLowerCase()} back`}
            onClick={() => {
              onMove(standard);
              onSave(standard);
            }}
          >
            <X size={16} aria-hidden="true" />
          </button>
        )}
        <span className="ed-slider-value">{words(value)}</span>
      </div>
      {hint && <div className="ed-hint">{hint}</div>}
      <input
        type="range"
        aria-label={label}
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onMove(Number(e.target.value))}
        onPointerUp={save}
        onKeyUp={save}
      />
    </div>
  );
}
