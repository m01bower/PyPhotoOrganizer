/**
 * Map storage (Spec 7, Settings › Map storage): the built-in world map and every downloaded
 * area with its status and size, Remove (the world map is always kept), a downloading area's
 * progress, and Add an area… (the part of the map in view, or typed bounds).
 */
import { useCallback, useEffect, useState } from "react";
import { call, callAll } from "../api/client";
import type { JobStatus, MapArea, MapBounds } from "../api/types";
import { useNotices } from "../state/notices";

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

export function MapStorage({ visible, onClose }: Props) {
  const { fail, notify } = useNotices();
  const [areas, setAreas] = useState<MapArea[] | null>(null);
  const [jobs, setJobs] = useState<Record<number, JobStatus>>({});
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");

  const load = useCallback(async () => {
    try {
      setAreas(await callAll<"places/list_map_areas", MapArea>("places/list_map_areas", {}));
    } catch (e) {
      fail(e, "Map storage could not be read");
    }
  }, [fail]);

  useEffect(() => {
    void load();
  }, [load]);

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

  const add = async () => {
    if (!name.trim()) {
      notify("Give the area a name first.");
      return;
    }
    if (!visible) {
      notify("Open the map and move it to the area first.");
      return;
    }
    try {
      await call("places/start_map_area_download", { name: name.trim(), bounds: visible });
      notify(`Downloading street-level detail for ${name.trim()}.`, "done");
      setAdding(false);
      setName("");
      void load();
    } catch (e) {
      fail(e, "The area could not be added");
    }
  };

  const total = (areas ?? []).reduce((n, a) => n + a.size_bytes, 0);
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal map-storage" role="dialog" aria-label="Map storage" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <strong>Map storage</strong>
          <span className="muted">The map works offline. The whole world down to town level is built in.</span>
          <span className="spacer" />
          <button className="btn ghost" aria-label="Close map storage" onClick={onClose}>
            ×
          </button>
        </div>
        <div className="modal-body">
          <div className="storage-total">
            <span>
              <strong>{sizeWords(total)} used on this computer</strong>
              <br />
              <span className="muted">
                {Math.max(0, (areas?.length ?? 1) - 1)} areas with street-level detail, plus the world map
              </span>
            </span>
            <span className="spacer" />
            <button className="btn" onClick={() => setAdding(true)}>
              + Add an area…
            </button>
          </div>
          {adding && (
            <div className="storage-add">
              <input
                autoFocus
                placeholder="Name, e.g. Andalusia"
                aria-label="Area name"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <span className="muted">The part of the map in view now is downloaded.</span>
              <button className="btn primary" onClick={() => void add()}>
                Download
              </button>
            </div>
          )}
          <table className="table">
            <thead>
              <tr>
                <th>Area</th>
                <th>Status</th>
                <th>Size</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {areas?.map((a) => {
                const job = a.job_id !== null ? jobs[a.job_id] : undefined;
                return (
                  <tr key={a.area_id}>
                    <td>
                      <strong>{a.status === "built_in" ? "The whole world, to town level" : a.name}</strong>
                      <br />
                      <span className="muted">
                        {a.status === "built_in"
                          ? "Built in"
                          : a.automatic
                            ? "Detail downloaded for your photos"
                            : "Added by you"}
                      </span>
                    </td>
                    <td>
                      {a.status === "downloading" ? (
                        <>
                          Downloading
                          {job?.progress_total
                            ? ` ${Math.round((100 * job.progress_done) / job.progress_total)}%`
                            : "…"}
                          <progress max={job?.progress_total ?? 1} value={job?.progress_done ?? 0} />
                        </>
                      ) : a.status === "failed" ? (
                        <span className="warn">Download failed</span>
                      ) : (
                        "Up to date"
                      )}
                    </td>
                    <td>{sizeWords(a.size_bytes)}</td>
                    <td>
                      {a.status === "built_in" ? (
                        <span className="muted">Always kept</span>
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
      </div>
    </div>
  );
}
