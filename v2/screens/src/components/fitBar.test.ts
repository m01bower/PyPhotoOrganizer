import { describe, expect, it } from "vitest";
import { behindMore } from "./fitBar";

const USE = ["Rotate", "Delete", "Edit", "Print"]; // most used first
const W = { Rotate: 100, Delete: 100, Edit: 100, Print: 100 };

describe("the buttons behind More", () => {
  it("none when all fit", () => expect(behindMore(USE, W, 400, 80)).toEqual([]));
  it("the least used go first, with room kept for More itself", () => {
    expect(behindMore(USE, W, 399, 80)).toEqual(["Print"]);
    expect(behindMore(USE, W, 379, 80)).toEqual(["Edit", "Print"]);
    expect(behindMore(USE, W, 180, 80)).toEqual(["Delete", "Edit", "Print"]);
  });
  it("never more than fits, at any width", () => {
    for (let room = 80; room < 400; room++) {
      const gone = behindMore(USE, W, room, 80);
      expect((USE.length - gone.length) * 100 + 80).toBeLessThanOrEqual(room);
    }
  });
});
