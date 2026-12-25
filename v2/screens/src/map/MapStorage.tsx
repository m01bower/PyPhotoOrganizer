/**
 * Map storage (Spec 7, Settings › Map storage): the built-in world map and every downloaded
 * area with its status and size, Remove (the world map is always kept), a downloading area's
 * progress, and Add an area… (not shown while this computer cannot download areas): the part of the map in view when opened from the map, or a place
 * found by name (places.find_places) when opened from Settings.
 *
 * MapStoragePanel is the content, shown in Settings › Map storage (with the two map settings) and
 * in the dialog the map's own Map storage button opens.
 */
import { NO_ADDING, NO_NAMES, NO_WORLD, NO_WORLD_TITLE, useMapData } from "./MapData";
import { useLibraryVersion } from "../state/changes";
import { Globe, Plus } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { call, callAll } from "../api/client";
import type { JobStatus, MapArea, MapBounds, PlaceName } from "../api/types";
import { useNotices } from "../state/notices";
import { CloseButton } from "../components/CloseButton";
import { Modal } from "../components/Dialogs";
import { COUNTRIES_TITLE, CountryChooser } from "./CountryChooser";

/** Degrees around a found place that its area covers: a town, a region or a country. */
const REACH: Record<PlaceName["level"], number> = { city: 0.25, region: 1.5, country: 4 };

export function placeBounds(p: PlaceName): MapBounds {
  const d = REACH[p.level];
  return {
    south: Math.max(-85, p.latitude - d),
    north: Math.min(85, p.latitude + d),
    west: ((p.longitude - d + 540) % 360) - 180,
    east: ((p.longitude + d + 540) % 360) - 180,
  };
}

export function sizeWords(bytes: number): string {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
  if (bytes >= 1e3) return `${Math.round(bytes / 1e3)} KB`;
  return `${bytes} bytes`;
}

interface Props {
  /** The map's visible area, offered for Add an area…; null when no map is open. */
  visible: MapBounds | null;
  onClose: () => void;
}

/** The dialog the map's Map storage button opens. */
export function MapStorage({ visible, onClose }: Props) {
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal map-storage" role="dialog" aria-label="Map storage" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <strong>Map storage</strong>
          <span className="muted">The map works offline, from files on this computer.</span>
          <span className="spacer" />
          <CloseButton onClose={onClose} label="Close map storage" esc={false} />
        </div>
        <div className="modal-body">
          <MapStoragePanel visible={visible} />
        </div>
      </div>
    </div>
  );
}

export function MapStoragePanel({ visible, settings }: {
  visible: MapBounds | null;
  /** Settings › Map storage puts its two switches between the total and the list. */
  settings?: ReactNode;
}) {
  const { fail, notify } = useNotices();
  const [areas, setAreas] = useState<MapArea[] | null>(null);
  const [jobs, setJobs] = useState<Record<number, JobStatus>>({});
  const [adding, setAdding] = useState(false);
  const [countriesOpen, setCountriesOpen] = useState(false);
  const [name, setName] = useState("");
  const [found, setFound] = useState<PlaceName[] | null>(null);

  const load = useCallback(async () => {
    try {
      setAreas(await callAll<"places/list_map_areas", MapArea>("places/list_map_areas", {}));
    } catch (e) {
      fail(e, "Map storage could not be read");
    }
  }, [fail]);

  const version = useLibraryVersion("storage");
  useEffect(() => {
    void load();
  }, [load, version]);

  // While an area downloads, show its job's progress and refresh the list when it ends.
  const downloading = (areas ?? []).filter((a) => a.status === "downloading" && a.job_id !== null);
  useEffect(() => {
    if (!downloading.length) return;
    const t = window.setInterval(async () => {
      const got = await Promise.all(
        downloading.map((a) => call("jobs/get_job", { job_id: a.job_id as number }).catch(() => null)),
      );
      const next: Record<number, JobStatus> = {};
      got.forEach((j) => j && (next[j.job_id] = j));
      setJobs(next);
      if (got.some((j) => j && ["succeeded", "failed", "cancelled"].includes(j.state))) void load();
    }, 1500);
    return () => window.clearInterval(t);
  }, [downloading.map((a) => a.job_id).join(","), load]); // eslint-disable-line react-hooks/exhaustive-deps

  const remove = async (a: MapArea) => {
    try {
      await call("places/delete_map_area", { area_id: a.area_id });
      notify(`${a.name} removed; ${sizeWords(a.size_bytes)} freed.`, "done");
      void load();
    } catch (e) {
      fail(e, `${a.name} could not be removed`);
    }
  };

  const download = async (areaName: string, bounds: MapBounds) => {
    if (data?.can_add_areas === false) return notify(NO_ADDING, "warn");
    try {
      await call("places/start_map_area_download", { name: areaName, bounds });
      notify(`Downloading street-level detail for ${areaName}.`, "done");
      setAdding(false);
      setName("");
      setFound(null);
      void load();
    } catch (e) {
      fail(e, "The area could not be added");
    }
  };

  const add = async () => {
    if (!name.trim()) {
      notify(visible ? "Give the area a name first." : "Type a town, region or country first.");
      return;
    }
    if (visible) return download(name.trim(), visible);
    try {
      const r = await call("places/find_places", { text: name.trim(), page_size: 8 });
      setFound(r.items);
      if (!r.items.length) notify(`No place called “${name.trim()}” was found. ${data?.place_names === false ? NO_NAMES : "Try a nearby town, or open the map, move to the area and use its Map storage button."}`);
    } catch (e) {
      fail(e, "Finding the place");
    }
  };

  const data = useMapData();
  const canAdd = data?.can_add_areas !== false; // the line below says why when not
  const world = areas?.find((a) => a.area_id === "world");
  const noWorld = world?.status === "missing";
  const total = (areas ?? []).reduce((n, a) => n + a.size_bytes, 0);
  return (
    <div className="storage-panel">
      {countriesOpen && (
        <Modal title={COUNTRIES_TITLE} onClose={() => setCountriesOpen(false)} className="countries-dialog">
          <CountryChooser
            skipWords="Cancel"
            onSkip={() => setCountriesOpen(false)}
            onStarted={() => {
              setCountriesOpen(false);
              void load();
            }}
          />
        </Modal>
      )}
      <div className="storage-total">
        <Globe size={22} aria-hidden className="storage-globe" />
        <span>
          <strong>{sizeWords(total)} used on this computer</strong>
          <br />
          <span className="muted">
            {Math.max(0, (areas?.length ?? 1) - 1)} area{(areas?.length ?? 1) - 1 === 1 ? "" : "s"} with street-level detail, {noWorld ? "no world map" : "plus the world map"}
          </span>
        </span>
        <span className="spacer" />
        <button className="btn storage-add-btn" onClick={() => setCountriesOpen(true)}>
          <Plus size={14} aria-hidden /> Add countries…
        </button>
        {canAdd && (
          <button className="btn storage-add-btn" onClick={() => setAdding(true)}>
            <Plus size={14} aria-hidden /> Add an area…
          </button>
        )}
      </div>
      {(noWorld || data?.place_names === false || data?.can_add_areas === false) && (
        <p className="storage-missing" role="status">
          {noWorld && (
            <>
              <strong>{NO_WORLD_TITLE}.</strong> {NO_WORLD}{" "}
            </>
          )}
          {data?.place_names === false && <>{NO_NAMES} </>}
          {data?.can_add_areas === false && NO_ADDING}
        </p>
      )}
      {canAdd && adding && (
        <div className="storage-add">
          <input
            className="input"
            autoFocus
            placeholder={visible ? "Name, e.g. Andalusia" : "A town, region or country, e.g. Andalusia"}
            aria-label={visible ? "Area name" : "Place to add"}
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void add()}
          />
          <span className="muted">{visible ? "The part of the map in view now is downloaded." : "Its street-level detail is downloaded once."}</span>
          <button className="btn primary" onClick={() => void add()}>
            {visible ? "Download" : "Find"}
          </button>
        </div>
      )}
      {canAdd && found && found.length > 0 && (
        <ul className="storage-found" aria-label="Places found">
          {found.map((p) => {
            const label = [p.city, p.region, p.country].filter(Boolean).join(", ") || p.name;
            return (
              <li key={`${p.name}-${p.latitude}-${p.longitude}`}>
                <span>
                  {label} <span className="muted">· {p.level === "city" ? "town" : p.level}</span>
                </span>
                <button className="btn" onClick={() => void download(p.name, placeBounds(p))}>
                  Download
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {settings}
      <table className="table storage-table">
        <thead>
          <tr>
            <th>Area</th>
            <th>Status</th>
            <th className="num">Size</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {areas?.map((a) => {
            const job = a.job_id !== null ? jobs[a.job_id] : undefined;
            return (
              <tr key={a.area_id}>
                <td>
                  <strong>{a.area_id === "world" ? "The whole world, to town level" : a.name}</strong>
                  <br />
                  <span className="muted">
                    {a.status === "missing" ? "Should come with the app" : a.status === "built_in" ? "Built in" : a.automatic ? "Detail downloaded for your photos" : "Added by you"}
                  </span>
                </td>
                <td>
                  {a.status === "downloading" ? (
                    <>
                      Downloading
                      {job?.progress_total ? ` ${Math.round((100 * job.progress_done) / job.progress_total)}%` : "…"}
                      <progress max={job?.progress_total ?? 1} value={job?.progress_done ?? 0} />
                    </>
                  ) : a.status === "missing" ? (
                    <span className="warn">Not on this computer</span>
                  ) : a.status === "failed" ? (
                    <span className="warn">Download failed</span>
                  ) : (
                    "Up to date"
                  )}
                </td>
                <td className="num">{a.status === "missing" ? "—" : sizeWords(a.size_bytes)}</td>
                <td className="num">
                  {a.area_id === "world" ? (
                    a.status === "built_in" && <span className="muted">Always kept</span>
                  ) : (
                    <button className="btn" onClick={() => void remove(a)}>
                      Remove
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
