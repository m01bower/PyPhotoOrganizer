/** CC-091: the photos a search leaves out are named beside its count; a safety copy that failed is said. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { makeFilter } from "../api/filters";
import type { Filter } from "../api/types";
import { inReviewWords } from "./InReviewNote";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

describe("photos in Needs review, beside the count", () => {
  it("a search says how many more there are and shows them too", async () => {
    const found = makeFilter([{ type: "rule", kind: "camera", cameras: ["scan"] }]);
    engine.on("filters/find_photos", () => ({ chips: [], filter: found, photos: { items: [], next_cursor: "", total: 1 } }));
    engine.on("filters/get_review_counts", (p) => ((p.filter as Filter | null)?.include_in_review ? { in_review: 0, waiting: 0 } : { in_review: 2, waiting: 0 }));
    engine.on("filters/list_photos", (p) => ({ items: (p.filter as Filter | null)?.include_in_review ? [photo(1), photo(2), photo(3)] : [photo(1)], next_cursor: "", total: (p.filter as Filter | null)?.include_in_review ? 3 : 1 }));
    render(<App />);
    const field = await screen.findByLabelText("Search photos, tags, albums and folders");
    fireEvent.change(field, { target: { value: "scan" } });
    fireEvent.submit(field.closest("form") ?? field);
    expect(await screen.findByText("Search: scan")).toBeInTheDocument();
    expect(await screen.findByText(/2 more are in Needs review\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show them too" }));
    expect(await screen.findByText("3 photos")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(/more are in Needs review/)).toBeNull());
  });

  it("words", () => {
    expect(inReviewWords({ in_review: 23, waiting: 0 })).toBe("23 more are in Needs review.");
    expect(inReviewWords({ in_review: 3, waiting: 12 })).toBe("3 more are in Needs review and 12 more wait for your approval.");
    expect(inReviewWords({ in_review: 0, waiting: 1 })).toBe("1 more waits for your approval.");
    expect(inReviewWords({ in_review: 0, waiting: 0 })).toBe("");
  });
});

describe("the safety copy of a new version", () => {
  it("says when it could not be made, and that the app works", async () => {
    engine.on("storage/get_version_copy", () => ({ problem: "not enough free disk space", folder: "/lib" }));
    render(<App />);
    expect(await screen.findByText(/That did not work: not enough free disk space\. Your photos are fine/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close message" }));
    expect(screen.queryByText(/No safety copy was made/)).toBeNull();
  });
});
