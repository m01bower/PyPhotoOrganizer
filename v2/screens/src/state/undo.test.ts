import { describe, expect, it, vi } from "vitest";
import { UNDO_LIMIT, UndoHistory } from "./undo";

describe("the undo history", () => {
  it("takes back the newest change first, then the one before it", async () => {
    const h = new UndoHistory();
    const ran: string[] = [];
    h.push("Red X on: 1 photo", () => ran.push("red x"));
    h.push("Date set to 2019 for 3 photos", () => ran.push("date"));
    expect(h.newest?.text).toBe("Date set to 2019 for 3 photos");
    expect(await h.undo()).toMatchObject({ kind: "done", entry: { text: "Date set to 2019 for 3 photos" } });
    expect(h.newest?.text).toBe("Red X on: 1 photo");
    await h.undo();
    expect(ran).toEqual(["date", "red x"]);
    expect(await h.undo()).toEqual({ kind: "empty" });
  });

  it("waits for a change that is taken back over the network", async () => {
    const h = new UndoHistory();
    let done = false;
    h.push("Moved", () => new Promise<void>((r) => setTimeout(() => ((done = true), r()), 5)));
    await h.undo();
    expect(done).toBe(true);
  });

  it("drops a change whose undo fails and says why", async () => {
    const h = new UndoHistory();
    h.push("first", () => undefined);
    h.push("second", () => Promise.reject(new Error("The disk is gone")));
    const out = await h.undo();
    expect(out.kind).toBe("failed");
    expect(out.kind === "failed" && (out.error as Error).message).toBe("The disk is gone");
    expect(h.entries.map((e) => e.text)).toEqual(["first"]);
    h.push("third", () => {
      throw new Error("no");
    });
    expect((await h.undo()).kind).toBe("failed");
    expect(h.entries.map((e) => e.text)).toEqual(["first"]);
  });

  it(`keeps the newest ${UNDO_LIMIT} changes`, () => {
    const h = new UndoHistory();
    for (let i = 1; i <= UNDO_LIMIT + 5; i++) h.push(`change ${i}`, () => undefined);
    expect(h.entries).toHaveLength(UNDO_LIMIT);
    expect(h.entries[0].text).toBe("change 6");
    expect(h.newest?.text).toBe(`change ${UNDO_LIMIT + 5}`);
  });

  it("changes with the same key replace one another; forget drops them; listeners hear every change", () => {
    const h = new UndoHistory();
    const heard = vi.fn();
    h.subscribe(heard);
    h.push("mark", () => undefined);
    h.push("rejected 2", () => undefined, "waiting");
    h.push("rejected 3", () => undefined, "waiting");
    expect(h.entries.map((e) => e.text)).toEqual(["mark", "rejected 3"]);
    h.forget("waiting");
    expect(h.entries.map((e) => e.text)).toEqual(["mark"]);
    expect(heard).toHaveBeenCalledTimes(4);
  });
});

describe("one undo at a time", () => {
  it("a second undo waits for the first", async () => {
    const h = new UndoHistory();
    const order: string[] = [];
    h.push("older", () => order.push("older"));
    h.push("newer", () => new Promise<void>((r) => setTimeout(() => (order.push("newer"), r()), 10)));
    await Promise.all([h.undo(), h.undo()]);
    expect(order).toEqual(["newer", "older"]);
  });

  it("hands on the words an undo has of its own", async () => {
    const h = new UndoHistory();
    h.push("Tool bar hidden.", async () => "The tool bar is back.");
    expect(await h.undo()).toMatchObject({ kind: "done", said: "The tool bar is back." });
  });
});
