/** Item 8c/8d: plain words for export notes files, the own folder pattern, and the import skip list. */
import { describe, expect, it } from "vitest";
import { FORMAT_WORDS } from "../export/words";
import { OWN_PATTERN_NOTE } from "../settings/GeneralPage";
import { shownSkipped, withHiddenSkipped } from "../import/skippedFolders";

describe("plain words", () => {
  it("names the export notes files by what they are for, not by file type", () => {
    expect(FORMAT_WORDS.dop).toBe("Notes file for DxO PhotoLab");
    expect(FORMAT_WORDS.xmp).toMatch(/^Notes file beside each photo, for other programs/);
    expect(Object.values(FORMAT_WORDS).join(" ")).not.toMatch(/sidecar|\.dop|\.AAE/);
  });

  it("explains the own folder pattern with an example date", () => {
    expect(OWN_PATTERN_NOTE).toMatch(/\{YYYY\} the year \(2018\)/);
    expect(OWN_PATTERN_NOTE).toMatch(/puts a photo of 4 July 2018 in 2018 \/ 07/);
  });
});

describe("folders skipped at import", () => {
  const saved = ["@eaDir", ".git", "node_modules", "Thumbnails", "Previews"];
  it("hides the program folders from the list shown", () => {
    expect(shownSkipped(saved)).toEqual(["Thumbnails", "Previews"]);
  });
  it("keeps skipping them when the shown list is saved", () => {
    expect(withHiddenSkipped(["Thumbnails"], saved)).toEqual(["@eaDir", ".git", "node_modules", "Thumbnails"]);
  });
});
