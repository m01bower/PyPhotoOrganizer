/**
 * The "How alike" setting as a slider with plain words (CC-073), from "Only near copies" to "Loosely alike":
 * Settings › Import and the Find similar utility show the same control. The words under it say what the
 * chosen stop puts together; no fingerprint numbers are shown.
 */
import { useEffect, useState } from "react";
import { HOW_ALIKE_STOPS, nearestStop } from "./words";

export function HowAlikeSlider({ bits, onPick }: { bits: number | null; onPick: (bits: number) => void }) {
  const [at, setAt] = useState(() => (bits === null ? 2 : nearestStop(bits)));
  useEffect(() => {
    if (bits !== null) setAt(nearestStop(bits));
  }, [bits]);
  const stop = HOW_ALIKE_STOPS[at];
  const pick = (i: number) => {
    setAt(i);
    if (HOW_ALIKE_STOPS[i].bits !== bits) onPick(HOW_ALIKE_STOPS[i].bits);
  };
  return (
    <div className="how-alike">
      <input
        type="range"
        min={0}
        max={HOW_ALIKE_STOPS.length - 1}
        step={1}
        value={at}
        aria-label="How alike"
        aria-valuetext={stop.words}
        list="how-alike-stops"
        onChange={(e) => setAt(Number(e.target.value))}
        onMouseUp={(e) => pick(Number((e.target as HTMLInputElement).value))}
        onKeyUp={(e) => pick(Number((e.target as HTMLInputElement).value))}
        onBlur={(e) => pick(Number(e.target.value))}
      />
      <div className="how-alike-ends" aria-hidden="true">
        <span>{HOW_ALIKE_STOPS[0].words}</span>
        <span>{HOW_ALIKE_STOPS[HOW_ALIKE_STOPS.length - 1].words}</span>
      </div>
      <div className="how-alike-now">
        <strong>{stop.words}</strong>: {stop.note}
      </div>
    </div>
  );
}
