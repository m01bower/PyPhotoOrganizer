import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AlbumEditor } from "../albums/AlbumEditor";
import { ExportWindow } from "../albumexport/ExportWindow";
import { BackToPhotos } from "../components/BackToPhotos";
import { Modal, SavedFiltersWindow } from "../components/Dialogs";
import { DeleteMarked } from "../delete/DeleteMarked";
import { DeleteVault } from "../delete/DeleteVault";
import { EditView } from "../edit/EditView";
import { UnderwaterView } from "../edit/UnderwaterView";
import { CheckOutsWindow } from "../export/CheckOutsWindow";
import { ExportDialog } from "../export/ExportDialog";
import { HelpWindow } from "../help/HelpWindow";
import { ImportWindow } from "../import/ImportWindow";
import { LocationReview } from "../map/LocationReview";
import { MapWindow } from "../map/MapWindow";
import { MigrationWindow } from "../migration/MigrationWindow";
import { PeopleWindow } from "../people/PeopleWindow";
import { DuplicatesWindow } from "../review/DuplicatesWindow";
import { NeedsReviewWindow } from "../review/NeedsReviewWindow";
import { SettingsWindow } from "../settings/SettingsWindow";
import { SimilarWindow } from "../similar/SimilarWindow";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { UtilitiesWindow } from "../utilities/UtilitiesWindow";

vi.mock("maplibre-gl", () => {
  class FakeMap {
    on() {}
    addControl() {}
    remove() {}
  }
  return { Map: FakeMap, Marker: class {}, NavigationControl: class {}, ScaleControl: class {}, addProtocol: () => undefined, setWorkerUrl: () => undefined };
});
vi.mock("pmtiles", () => ({ Protocol: class { tile = () => undefined; } }));
vi.mock("maplibre-gl/dist/maplibre-gl.css", () => ({}));
vi.mock("maplibre-gl/dist/maplibre-gl-worker.mjs?url", () => ({ default: "/worker.mjs" }));

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

const nothing = () => undefined;
const windows: [string, (back: () => void) => JSX.Element][] = [
  ["Import", (b) => <ImportWindow onClose={b} onShowPhotos={nothing} onOpenUtilities={nothing} />],
  ["Album editor", (b) => <AlbumEditor onClose={b} onChanged={nothing} onOpenLarge={nothing} />],
  ["Needs review", (b) => <NeedsReviewWindow onClose={b} onOther={nothing} onCompareSidecar={nothing} onOpenLarge={nothing} onChanged={nothing} />],
  ["Duplicates", (b) => <DuplicatesWindow onClose={b} onCompare={nothing} onOpenLarge={nothing} onChanged={nothing} />],
  ["Edit view", (b) => <EditView ids={[1]} startId={1} onClose={b} onUnderwater={nothing} />],
  ["Underwater fix", (b) => <UnderwaterView ids={[1]} startId={1} onClose={b} onEditTools={nothing} />],
  ["Utilities", (b) => <UtilitiesWindow onOpenImportHistory={nothing} onClose={b} />],
  ["Map", (b) => <MapWindow start="map" onClose={b} />],
  ["Location review", (b) => <LocationReview onBack={nothing} onClose={b} />],
  ["Delete marked", (b) => <DeleteMarked offerIds={[]} onClose={b} onDone={nothing} />],
  ["Delete vault", (b) => <DeleteVault onClose={b} onChanged={nothing} />],
  ["Help", (b) => <HelpWindow page={null} onPage={nothing} onClose={b} onCommand={nothing} onEnter={{ current: nothing }} />],
  ["Settings", (b) => <SettingsWindow page="appearance" onPage={nothing} theme={{ choice: "system", setChoice: nothing }} onClose={b} />],
  ["People", (b) => <PeopleWindow onClose={b} />],
  ["Migration", (b) => <MigrationWindow onClose={b} />],
  ["Saved filters", (b) => <SavedFiltersWindow onOpen={nothing} onClose={b} />],
  ["Export to a photo frame", (b) => <ExportWindow onClose={b} />],
  ["Export", (b) => <ExportDialog photoIds={[1]} onClose={b} onShowCheckOuts={nothing} />],
  ["Checked-out photos", (b) => <CheckOutsWindow onClose={b} />],
  ["Similar photos", (b) => <SimilarWindow photoId={null} onCompare={nothing} onOpenLarge={nothing} onClose={b} />],
];

describe("Back to photos", () => {
  it.each(windows)("%s has Back to photos at the top left, and it closes the window", (_name, make) => {
    const back = vi.fn();
    const { container } = render(<NoticeProvider>{make(back)}</NoticeProvider>);
    const btn = screen.getByRole("button", { name: /Back to photos/ });
    // The first control of the window's top bar.
    expect(btn.parentElement?.querySelector("button")).toBe(btn);
    expect(container.querySelectorAll(".back-to-photos")).toHaveLength(1);
    fireEvent.click(btn);
    expect(back).toHaveBeenCalled();
  });

  it("goes back with Esc when asked, but not while typing or with a dialog open", () => {
    const back = vi.fn();
    const { unmount } = render(
      <div>
        <BackToPhotos onBack={back} esc />
        <input aria-label="Name" />
      </div>,
    );
    fireEvent.keyDown(screen.getByLabelText("Name"), { key: "Escape" });
    expect(back).not.toHaveBeenCalled();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(back).toHaveBeenCalledTimes(1);
    unmount();
    const again = vi.fn();
    render(
      <NoticeProvider>
        <BackToPhotos onBack={again} esc />
        <Modal title="Over it" onClose={nothing}>
          x
        </Modal>
      </NoticeProvider>,
    );
    fireEvent.keyDown(window, { key: "Escape" });
    expect(again).not.toHaveBeenCalled();
  });

  it("names where it goes when the window was opened from another one", () => {
    render(
      <NoticeProvider>
        <ExportWindow albumId={1} onClose={nothing} />
      </NoticeProvider>,
    );
    expect(screen.getByRole("button", { name: /Back to albums/ })).toBeInTheDocument();
  });

  it("a plain dialog has no Back to photos", () => {
    render(
      <Modal title="Rename" onClose={nothing}>
        x
      </Modal>,
    );
    expect(screen.queryByRole("button", { name: /Back to photos/ })).toBeNull();
  });
});
