/**
 * "Which countries do you want in more detail?" (CC-099, owner's request 25 Dec 2026). Shown once at the first start,
 * after the folders are set up, and from Settings › Map storage (Add countries…).
 *
 * The world map to zoom 8 (about 0.57 GB) always comes with it when it is not on this computer yet. The person picks
 * any countries from a searchable list, each with its size (about), to zoom 10; "even more detail (zoom 11)" per
 * country. The total is shown; Download starts one job in the background (world + countries, resumable). Skip for now
 * downloads nothing (the map then asks at first open). Countries already here are shown as such and removed in Map
 * storage.
 */
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import type { MapCountryChoices } from "../api/types";
import { useNotices } from "../state/notices";
import { sizeWords } from "./MapStorage";
import "../setup/setup.css";

export const COUNTRIES_TITLE = "Which countries do you want in more detail?";

export function CountryChooser({ onStarted, onSkip, skipWords = "Skip for now" }: {
  /** The download job started (it runs in the background). */
  onStarted: (jobId: number) => void;
  onSkip: () => void;
  skipWords?: string;
}) {
  const { fail } = useNotices();
  const [choices, setChoices] = useState<MapCountryChoices | null>(null);
  const [failed, setFailed] = useState(false);
  const [find, setFind] = useState("");
  const [picked, setPicked] = useState<Record<string, 10 | 11>>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    call("places/get_map_country_choices", {})
      .then((c) => live && setChoices(c))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);

  const shown = useMemo(() => {
    const words = find.trim().toLowerCase();
    return (choices?.items ?? []).filter((c) => !words || c.name.toLowerCase().includes(words));
  }, [choices, find]);

  if (failed) {
    return (
      <div className="countries">
        <p>The list of countries could not be read now. You can add countries later in Settings › Map storage.</p>
        <div className="countries-actions">
          <button className="btn primary" onClick={onSkip}>{skipWords}</button>
        </div>
      </div>
    );
  }
  if (!choices) return <p className="countries muted" role="status">Measuring the sizes of the maps…</p>;

  const byCode = Object.fromEntries(choices.items.map((c) => [c.code, c]));
  const countriesTotal = Object.entries(picked).reduce((sum, [code, z]) => {
    const c = byCode[code];
    return sum + ((z === 11 ? c?.size_bytes_more : c?.size_bytes) ?? 0);
  }, 0);
  const total = countriesTotal + (choices.world_on_computer ? 0 : choices.world_size_bytes);
  const unknown = Object.keys(picked).some((code) => byCode[code]?.size_bytes == null);
  const count = Object.keys(picked).length;

  const toggle = (code: string) =>
    setPicked((p) => {
      const next = { ...p };
      if (next[code]) delete next[code];
      else next[code] = 10;
      return next;
    });
  const more = (code: string, on: boolean) => setPicked((p) => ({ ...p, [code]: on ? 11 : 10 }));

  const start = async () => {
    if (!count && choices.world_on_computer) return onSkip();
    setBusy(true);
    try {
      const job = await call("places/start_map_countries_download", {
        countries: Object.entries(picked).map(([code, max_zoom]) => ({ code, max_zoom })),
      });
      onStarted(job);
    } catch (e) {
      fail(e, "The map could not be downloaded");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="countries">
      <p>
        {choices.world_on_computer
          ? "The world map is on this computer."
          : `The world map comes with it: the whole world down to large towns, about ${sizeWords(choices.world_size_bytes)}.`}{" "}
        Pick the countries where you take photos to see them closer (down to small towns). You can change this later in
        Settings › Map storage.
      </p>
      {choices.offline && (
        <p className="countries-note" role="status">
          This computer is not connected to the internet, so the sizes can't be measured now
          {choices.items.some((c) => c.size_bytes != null) ? " (they are from the last time)" : ""}.
        </p>
      )}
      <input
        className="countries-find"
        type="search"
        placeholder="Find a country"
        aria-label="Find a country"
        value={find}
        onChange={(e) => setFind(e.target.value)}
      />
      <ul className="countries-list" aria-label="Countries">
        {shown.map((c) => {
          const z = picked[c.code];
          const here = c.chosen_zoom != null;
          return (
            <li key={c.code} className={z ? "on" : undefined}>
              <label>
                <input type="checkbox" checked={!!z || here} onChange={() => !here && toggle(c.code)} aria-label={c.name} />
                <span className="countries-name">{c.name}</span>
                <span className="countries-size muted">
                  {here ? `on this computer (level ${c.chosen_zoom})` : c.size_bytes != null ? `about ${sizeWords(z === 11 ? c.size_bytes_more ?? 0 : c.size_bytes)}` : ""}
                </span>
              </label>
              {z && (
                <label className="countries-more">
                  <input type="checkbox" checked={z === 11} onChange={(e) => more(c.code, e.target.checked)} />
                  Even more detail (zoom 11){c.size_bytes_more != null ? `: about ${sizeWords(c.size_bytes_more)}` : ""}
                </label>
              )}
            </li>
          );
        })}
        {!shown.length && <li className="muted">No country is called that.</li>}
      </ul>
      <div className="countries-actions">
        <span className="countries-total" role="status">
          {count ? `${count} countr${count === 1 ? "y" : "ies"}` : "No country chosen"}
          {total ? ` · in all about ${sizeWords(total)}${unknown ? " and more" : ""}` : ""}
        </span>
        <span className="spacer" />
        <button className="btn" onClick={onSkip}>{skipWords}</button>
        <button className="btn primary" onClick={() => void start()} aria-busy={busy}>
          {total ? `Download (about ${sizeWords(total)})` : "Done"}
        </button>
      </div>
      <p className="muted countries-credit">Map data © OpenStreetMap contributors · Protomaps · country outlines Natural Earth.</p>
    </div>
  );
}
