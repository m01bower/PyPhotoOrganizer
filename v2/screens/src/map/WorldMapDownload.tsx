/**
 * The world map is downloaded the first time the map is opened (CC-098, owner's decision 24 Dec 2026). It is not
 * bundled (about 3.6 GB): the map asks first, showing the size, with Cancel. While it downloads a bar shows how far
 * it has got; a stopped or failed download says why in plain words (offline says so) and Try again goes on from
 * where it stopped. After Cancel the note over the map keeps a Download the map… button; it is not asked again
 * until the app is started again.
 */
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
export const OFFLINE_HINT = "This computer is not connected to the internet, so the map can't be downloaded now.";

export function WorldMapDownload({ pollMs = 1500 }: { pollMs?: number }) {
  const { fail } = useNotices();
  const [offer, setOffer] = useState<WorldMapOffer | null>(null);
  const [open, setOpen] = useState(false);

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

  const downloading = offer?.state === "downloading";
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
  const stop = async () => {
    if (offer?.job_id == null) return;
    try {
      await call("jobs/cancel_job", { job_id: offer.job_id });
    } catch (e) {
      fail(e, "The download could not be stopped");
    }
    await load();
  };

  if (!offer || offer.state === "on_computer") return null;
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
      <p>The map of the world is about {size}. It is downloaded once and then works offline. Without it your photos still show where they were taken, as numbered bubbles.</p>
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
