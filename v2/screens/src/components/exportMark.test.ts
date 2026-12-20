/** The sidebar's mark on an album that copies to a frame or folder says what waits: "to add" only for photos not there yet. */
import { describe, expect, it } from "vitest";
import { exportWords } from "./Sidebar";

describe("what waits to be copied", () => {
  it("a copy that only needs replacing is not one to add (an album deleted and brought back with Undo)", () => {
    expect(exportWords({ add: 0, update: 1, remove: 0 })?.short).toBe("1 to update");
    expect(exportWords({ add: 6, update: 0, remove: 0 })?.short).toBe("6 to add");
  });
  it("several kinds are one number, told apart in the tooltip; nothing waiting is up to date", () => {
    expect(exportWords({ add: 2, update: 1, remove: 3 })).toEqual({ short: "6 to copy", full: "Waiting for the next copy: 2 to add, 1 to update, 3 to take off" });
    expect(exportWords({ add: 0, update: 0, remove: 0 })).toBeNull();
  });
});
