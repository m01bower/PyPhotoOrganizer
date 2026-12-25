/**
 * The world map is downloaded the first time the map is opened (CC-098, owner's decision 24 Dec 2026). It is not
 * bundled (about 3.6 GB): the map asks first, showing the size, with Cancel. While it downloads a bar shows how far
 * it has got; a stopped or failed download says why in plain words (offline says so) and Try again goes on from
 * where it stopped. After Cancel the note over the map keeps a Download the map… button; it is not asked again
 * until the app is started again.
 *
 * CC-099 (owner's decision 25 Dec 2026): the first download is the whole world to zoom 8 (about 0.57 GB), cut from
 * Protomaps' daily build. Zooming stops at what is downloaded; at the closest zoom a small line at the foot of the
 * map says "For more detail: Download more map…", which asks first with the size and adds the next level for the
 * whole world (up to zoom 10). When it is added the map may zoom one level closer.
 */
import type { Map as MlMap } from "maplibre-gl";
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import type { WorldMapOffer } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { sizeWords } from "./MapStorage";

let askedThisRun = false;
/** For tests: as if the app had just started. */
export function forgetWorldMapAsked() {
  askedThisRun = false;
}

export const ASK_TITLE = "Download the map?";
export const MORE_TITLE = "Download more map?";
export const MORE_LINE = "For more detail:";
export const OFFLINE_HINT = "This computer is not connected to the internet, so the map can't be downloaded now.";

export function WorldMapDownload({ pollMs = 1500, map = null }: { pollMs?: number; map?: MlMap | null }) {
  const { fail } = useNotices();
  const [offer, setOffer] = useState<WorldMapOffer | null>(null);
  const [open, setOpen] = useState(false);
  const [askMore, setAskMore] = useState(false);
  const [zoom, setZoom] = useState<number | null>(null);

  // How close the map is: the "Download more map…" line shows only at the closest zoom.
  useEffect(() => {
    if (!map) return;
    const seen = () => setZoom(map.getZoom?.() ?? null);
    seen();
    map.on("zoomend", seen);
    return () => {
      map.off?.("zoomend", seen);
    };
  }, [map]);
  // A level added: the map may now zoom that much closer (never less close: an area goes deeper).
  const maxZoom = offer?.max_zoom ?? null;
  useEffect(() => {
    if (map?.setMaxZoom && maxZoom != null && map.getMaxZoom() < maxZoom) map.setMaxZoom(maxZoom);
  }, [map, maxZoom]);

  const load = useCallback(async () => {
    try {
      const o = await call("places/get_world_map_offer", {});
      setOffer(o);
      return o;
    } catch {
      return null; // an engine that can't say: nothing is claimed
    }
  }, []);

  useEffect(() => {
    void load().then((o) => {
      if (o && o.state !== "on_computer" && !askedThisRun) {
        askedThisRun = true;
        setOpen(true);
      }
    });
  }, [load]);

  const downloading = offer?.state === "downloading" || offer?.more?.state === "downloading";
  useEffect(() => {
    if (!downloading) return;
    const t = window.setInterval(() => void load(), pollMs);
    return () => window.clearInterval(t);
  }, [downloading, load, pollMs]);

  const start = async () => {
    try {
      await call("places/start_world_map_download", {});
      await load();
    } catch (e) {
      fail(e, "The map could not be downloaded");
      await load();
    }
  };
  const startMore = async () => {
    try {
      await call("places/start_world_map_download", { more: true });
      await load();
    } catch (e) {
      fail(e, "More of the map could not be downloaded");
      await load();
    }
  };
  const stop = async () => {
    const jobId = offer?.job_id ?? offer?.more?.job_id ?? null;
    if (jobId == null) return;
    try {
      await call("jobs/cancel_job", { job_id: jobId });
    } catch (e) {
      fail(e, "The download could not be stopped");
    }
    await load();
  };

  if (!offer) return null;
  if (offer.state === "on_computer") return <MoreMap offer={offer} zoom={zoom} open={askMore} setOpen={setAskMore} start={startMore} stop={stop} />;
  const size = sizeWords(offer.size_bytes);
  const pct = offer.size_bytes ? Math.min(100, Math.floor((offer.downloaded_bytes / offer.size_bytes) * 100)) : 0;

  const body =
    offer.state === "unavailable" ? (
      <p>The map is about {size}, but this copy of the app does not say where to download it from. Your photos still show where they were taken, as numbered bubbles.</p>
    ) : offer.state === "downloading" ? (
      <>
        <p>Downloading the map: {sizeWords(offer.downloaded_bytes)} of {size}. You can go on using the app.</p>
        <progress max={100} value={pct} aria-label="Map download" />
      </>
    ) : offer.state === "stopped" ? (
      <>
        <p>{offer.offline ? OFFLINE_HINT : offer.problem ?? "The download stopped."} {sizeWords(offer.downloaded_bytes)} of {size} is already here; Try again goes on from there.</p>
      </>
    ) : (
      <p>The map of the world is about {size} (the whole world, down to large towns). It is downloaded once and then works offline. Without it your photos still show where they were taken, as numbered bubbles.</p>
    );
  const foot =
    offer.state === "unavailable" ? (
      <button className="btn" onClick={() => setOpen(false)}>OK</button>
    ) : offer.state === "downloading" ? (
      <>
        <button className="btn" onClick={() => void stop()}>Stop download</button>
        <button className="btn primary" onClick={() => setOpen(false)}>Hide</button>
      </>
    ) : (
      <>
        <button className="btn" onClick={() => setOpen(false)}>Cancel</button>
        <button className="btn primary" onClick={() => void start()}>{offer.state === "stopped" ? "Try again" : `Download (${size})`}</button>
      </>
    );

  return (
    <>
      {!open && offer.state !== "unavailable" && (
        <div className="map-world-download" role="status">
          {offer.state === "downloading" ? `Downloading the map: ${pct}%` : offer.state === "stopped" ? "The map download stopped." : "The map is not downloaded yet."}{" "}
          <button className="btn" onClick={() => setOpen(true)}>{offer.state === "downloading" ? "Show" : "Download the map…"}</button>
        </div>
      )}
      {open && (
        <Modal title={ASK_TITLE} onClose={() => setOpen(false)} foot={foot} className="world-map-ask">
          {body}
        </Modal>
      )}
    </>
  );
}

/** At the closest zoom: "For more detail: Download more map…", which asks first with the size (CC-099). */
function MoreMap({ offer, zoom, open, setOpen, start, stop }: {
  offer: WorldMapOffer;
  zoom: number | null;
  open: boolean;
  setOpen: (v: boolean) => void;
  start: () => Promise<void>;
  stop: () => Promise<void>;
}) {
  const more = offer.more;
  if (!more) return null;
  const atClosest = zoom != null && offer.max_zoom != null && zoom >= offer.max_zoom - 0.05;
  const size = sizeWords(more.size_bytes);
  const pct = more.size_bytes ? Math.min(100, Math.floor((more.downloaded_bytes / more.size_bytes) * 100)) : 0;
  const busy = more.state === "downloading";
  if (!open && !busy && !atClosest) return null;
  return (
    <>
      {!open && (
        <div className="map-more-detail" role="status">
          {busy ? `Downloading more map: ${pct}%` : more.state === "stopped" ? "The download of more map stopped." : MORE_LINE}{" "}
          <button className="btn" onClick={() => setOpen(true)}>{busy ? "Show" : "Download more map…"}</button>
        </div>
      )}
      {open && (
        <Modal
          title={MORE_TITLE}
          onClose={() => setOpen(false)}
          className="world-map-ask"
          foot={
            busy ? (
              <>
                <button className="btn" onClick={() => void stop()}>Stop download</button>
                <button className="btn primary" onClick={() => setOpen(false)}>Hide</button>
              </>
            ) : (
              <>
                <button className="btn" onClick={() => setOpen(false)}>Cancel</button>
                <button className="btn primary" onClick={() => void start()}>{more.state === "stopped" ? "Try again" : `Download (${size})`}</button>
              </>
            )
          }
        >
          {busy ? (
            <>
              <p>Downloading more map: {sizeWords(more.downloaded_bytes)} of {size}. You can go on using the app.</p>
              <progress max={100} value={pct} aria-label="Map download" />
            </>
          ) : more.state === "stopped" ? (
            <p>{more.offline ? OFFLINE_HINT : more.problem ?? "The download stopped."} {sizeWords(more.downloaded_bytes)} of {size} is already here; Try again goes on from there.</p>
          ) : (
            <p>The map on this computer goes down to level {offer.max_zoom}. Level {more.zoom} adds more detail for the whole world: about {size} (the whole world, down to large towns). It is downloaded once and then works offline.</p>
          )}
        </Modal>
      )}
    </>
  );
}
