import { describe, expect, it } from "vitest";
import { combineFilters, issueSeriousness, makeFilter, plainDate, ruleOf, ruleValue, sortIssues, withRule } from "../api/filters";
import type { FilterRule } from "../api/types";

const fav: FilterRule = { type: "rule", kind: "favourite" };

describe("filters", () => {
  it("combines the node filter and the bar with and", () => {
    const a = makeFilter([fav]);
    const b = makeFilter([{ type: "rule", kind: "years", years: [2019] }]);
    expect(combineFilters(null, null)).toBeNull();
    expect(combineFilters(a, null)).toBe(a);
    const both = combineFilters(a, b)!;
    expect(both.root.items).toHaveLength(2);
    expect(both.root.items.every((i) => i.join === "and" && i.node.type === "group")).toBe(true);
  });

  it("replaces, adds and removes the top-level rule of a kind", () => {
    let f = withRule(null, "favourite", fav);
    expect(ruleOf(f, "favourite")).toEqual(fav);
    f = withRule(f, "favourite", { ...fav, negate: true });
    expect(f.root.items).toHaveLength(1);
    expect(ruleOf(f, "favourite")?.negate).toBe(true);
    f = withRule(f, "favourite", null);
    expect(f.root.items).toHaveLength(0);
  });

  it("reads rule values in plain words", () => {
    expect(ruleValue({ type: "rule", kind: "date_window", ranges: [{ start: "2019-06-14", end: "2019-06-21" }] })).toBe("14 to 21 June 2019");
    expect(ruleValue({ type: "rule", kind: "rating", number_ranges: [{ min: 4, max: null }] })).toBe("4 stars or more");
    expect(ruleValue({ type: "rule", kind: "original_folder", folder: "D:/Cards/Italy 2019" })).toBe("Italy 2019");
    expect(ruleValue({ type: "rule", kind: "issue", issues: ["no_date"] })).toBe("No date of its own");
    expect(plainDate("2019-06")).toBe("June 2019");
  });

  it("puts the worst issue first", () => {
    expect(sortIssues(["similar_stack", "dates_disagree", "no_date"])).toEqual(["dates_disagree", "no_date", "similar_stack"]);
    expect(issueSeriousness("unknown_kind")).toBe("yellow");
  });
});
