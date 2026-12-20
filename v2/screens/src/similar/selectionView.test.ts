import { describe, expect, it } from "vitest";
import { detail, photo } from "../test/fakeEngine";
import type { PhotoDetail } from "../api/types";
import { selectionView } from "./selectionView";

const place = (p: Partial<NonNullable<PhotoDetail["place"]>> | null) =>
  detail(photo(1), { place: p && ({ latitude: 43.31822, longitude: 11.33064, country: null, region: null, city: null, ...p } as PhotoDetail["place"]) });
const shown = (d: PhotoDetail) => selectionView([d]).rows.find((r) => r.field === "place")!.values[0].value;

describe("Compare: the Place row", () => {
  it("a photo with a position but no place name says where it is, not Blank", () => {
    expect(shown(place({}))).toBe("On the map (43.318, 11.331)");
    expect(shown(place({ city: "Siena", country: "Italy" }))).toBe("Siena, Italy");
    expect(shown(place(null))).toBeNull();
  });
});
