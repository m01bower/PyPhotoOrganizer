/**
 * Print… (CC-073): Ctrl+P and right-click › Print… in every grid and the large view. The chosen photos, one on
 * each page, each fitted to its page and turned the way the photo is (a wide photo prints on a landscape page,
 * a tall one on a portrait page), with its title under it when "Title under each photo" is on (kept on this
 * device). The window shows the pages first; Print… opens the computer's own print window (the printer, the
 * paper and the number of copies are chosen there). Nothing is written anywhere.
 *
 * How: the pages are drawn into a print-only part of this page (.print-sheets, shown only when printing,
 * styles.css @media print) and window.print() opens the system print window (in the desktop app Electron's
 * webContents.print with its dialog: no new window, nothing more allowed). Each page names its own paper
 * turn (CSS named pages, @page landscape and @page portrait).
 * Later (Spec 7, Print): 2, 4 or 6 photos on a page, a contact sheet, captions, paper and margins.
 */
import { Printer } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { call, photoImage } from "../api/client";
import type { PhotoSummary } from "../api/types";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { Modal } from "./Dialogs";

const TITLES_KEY = "pyphoto.print.titles";
/** More than this many pages asks the operator to choose fewer (a print window this large is slow). */
export const MOST_PAGES = 200;
/** The longest wait for the full-size pictures before the print window opens anyway. */
const PICTURE_WAIT_MS = 20_000;

type Turn = "landscape" | "portrait";

function readTitles(): boolean {
  try {
    return localStorage.getItem(TITLES_KEY) !== "off";
  } catch {
    return true;
  }
}

/** The paper turn for a photo of this shape: wider than tall prints on a landscape page. */
export function pageTurn(width: number, height: number): Turn {
  return width > height ? "landscape" : "portrait";
}

/** "Print 3 photos, one on each page" / "Print this photo". */
export function printWords(n: number): string {
  return n === 1 ? "Print this photo" : `Print ${n.toLocaleString()} photos, one on each page`;
}

export function PrintWindow({ ids, onClose }: { ids: number[]; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const list = ids.slice(0, MOST_PAGES);
  const [photos, setPhotos] = useState<(PhotoSummary | null)[]>(() => list.map((id) => photoStore.get(id) ?? null));
  const [turns, setTurns] = useState<Record<number, Turn>>({});
  const [withTitles, setWithTitles] = useState(readTitles);
  const [printing, setPrinting] = useState(false);
  /** Full-size pictures that could not be read (the disk is not connected): the large thumbnail prints instead. */
  const [fallback, setFallback] = useState<Set<number>>(new Set());
  const sheets = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (ids.length > MOST_PAGES) notify(`Only the first ${MOST_PAGES} photos are printed at a time. Choose fewer to print the rest.`, "warn");
    const missing = list.filter((id) => !photoStore.get(id));
    if (!missing.length) return;
    let live = true;
    Promise.all(missing.map((photo_id) => call("filters/get_photo", { photo_id }).then((d) => d.summary).catch(() => null))).then((got) => {
      if (!live) return;
      photoStore.put(got.filter((p): p is PhotoSummary => !!p));
      setPhotos(list.map((id) => photoStore.get(id) ?? null));
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const setTitles = (on: boolean) => {
    setWithTitles(on);
    try {
      localStorage.setItem(TITLES_KEY, on ? "on" : "off");
    } catch {
      /* not kept */
    }
  };

  const ready = photos.filter((p): p is PhotoSummary => !!p);

  // Print…: the pages are drawn (full size), each picture waited for so no page prints empty, then the
  // computer's print window opens; the pages go again once it closes.
  const print = useCallback(() => {
    if (!ready.length) return notify("The photos are still loading: try again in a moment.", "info");
    setPrinting(true);
  }, [ready.length, notify]);
  useEffect(() => {
    if (!printing) return;
    let live = true;
    const done = () => live && setPrinting(false);
    const imgs = [...(sheets.current?.querySelectorAll("img") ?? [])];
    // a picture that never answers (a disk asleep) does not hold the print window back for long
    const atMost = new Promise((r) => setTimeout(r, PICTURE_WAIT_MS));
    const loaded = Promise.all(imgs.map((img) => (img.complete && img.naturalWidth ? Promise.resolve() : new Promise((r) => {
      img.addEventListener("load", r);
      // a full-size picture that cannot be read is swapped for the large thumbnail: wait for that one too
      img.addEventListener("error", () => !img.src.endsWith("/full") && r(null));
    }))));
    void Promise.race([loaded, atMost])
      .then(() => {
        if (!live) return;
        window.addEventListener("afterprint", done, { once: true });
        try {
          window.print();
        } catch (e) {
          fail(e, "Print");
          done();
        }
      });
    return () => {
      live = false;
      window.removeEventListener("afterprint", done);
    };
  }, [printing, fail]);

  return (
    <>
      <Modal
        title="Print"
        onClose={onClose}
        className="print-window"
        foot={
          <>
            <label className="check-line big-check">
              <input type="checkbox" checked={withTitles} onChange={(e) => setTitles(e.target.checked)} /> Title under each photo
            </label>
            <span className="spacer" />
            <button className="btn ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn primary" onClick={print}>
              <Printer size={16} aria-hidden="true" /> Print…
            </button>
          </>
        }
      >
        <p className="muted">
          {printWords(list.length)}. Each photo fills its page and is turned to fit. Print… opens your computer's print window, where you choose the
          printer, the paper and how many copies.
        </p>
        <div className="print-preview" aria-label="Pages">
          {photos.map((p, i) => (
            <figure key={list[i]} className={`print-thumb ${turns[list[i]] ?? "portrait"}`} aria-label={`Page ${i + 1}`}>
              <div className="print-paper">
                {p ? (
                  <img
                    src={photoImage(p, "large")}
                    alt=""
                    onLoad={(e) => {
                      const img = e.currentTarget;
                      if (img.naturalWidth && img.naturalHeight) setTurns((t) => ({ ...t, [p.photo_id]: pageTurn(img.naturalWidth, img.naturalHeight) }));
                    }}
                  />
                ) : (
                  <span className="muted">Loading…</span>
                )}
                {withTitles && p?.title && <figcaption>{p.title}</figcaption>}
              </div>
              <div className="print-page-no muted small">Page {i + 1}</div>
            </figure>
          ))}
        </div>
      </Modal>
      {createPortal(
        <div ref={sheets} className="print-sheets" aria-hidden="true">
          {printing && ready.map((p) => (
            <section key={p.photo_id} className={`print-page ${turns[p.photo_id] ?? "portrait"}${withTitles && p.title ? " titled" : ""}`}>
              <img
                src={photoImage(p, fallback.has(p.photo_id) ? "large" : "full")}
                alt=""
                onError={() => setFallback((f) => (f.has(p.photo_id) ? f : new Set(f).add(p.photo_id)))}
              />
              {withTitles && p.title && <div className="print-title">{p.title}</div>}
            </section>
          ))}
        </div>,
        document.body,
      )}
    </>
  );
}
