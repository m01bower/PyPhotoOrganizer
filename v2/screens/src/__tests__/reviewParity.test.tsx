/**
 * Photo Review as the boards show it (PhotoReview*, LargePhoto*): the thumbnails' indicators, the
 * sidebar's Needs review names and badges, day headings with weekday and place, the Issues box with
 * "n of m", the View panel and the large view's top bar.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { IssuesBox, enteredAnswer } from "../components/IssuesBox";
import { headingWords } from "../components/PhotoGrid";
import { PhotoCell } from "../components/PhotoCell";
import { subAlbumsOf, viewWords, withSubAlbums } from "../components/ViewPicker";
import { makeFilter } from "../api/filters";
import { NoticeProvider } from "../state/notices";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
});
afterEach(() => engine.restore());

function cell(id: number) {
  return screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
}

describe("thumbnail indicators", () => {
  it("shows a warning sign for an issue, else the waiting date level, and the edited mark", () => {
    const { rerender, container } = render(
      <PhotoCell photo={photo(1, { date_level: 2, review_status: "Pending", has_issue: false })} photoId={1} size="medium" selected={false} focused={false} />,
    );
    expect(container.querySelector(".badge.level-2")).toHaveTextContent("2");
    expect(container.querySelector(".badge.warn")).toBeNull();
    rerender(<PhotoCell photo={photo(1, { date_level: 3, review_status: "Pending", has_issue: true })} photoId={1} size="medium" selected={false} focused={false} />);
    expect(container.querySelector(".badge.level")).toBeNull();
    expect(container.querySelector(".badge.warn")).not.toBeNull();
    rerender(<PhotoCell photo={photo(1, { date_level: 2, review_status: "Approved", has_issue: true, is_edited: true })} photoId={1} size="medium" selected={false} focused={false} />);
    expect(container.querySelector(".badge.level")).toBeNull();
    expect(screen.getByLabelText("Has an issue")).toBeInTheDocument();
    expect(container.querySelector('[title="Edited"]')).not.toBeNull();
  });
});

describe("day headings", () => {
  it("add the weekday to a day's heading", () => {
    expect(headingWords({ key: "2019-06-14", keys: ["2019-06-14"], label: "14 June 2019", level: 1, count: 3, leaf: true })).toBe("Friday 14 June 2019");
    expect(headingWords({ key: "1988-07", keys: ["1988-07"], label: "July 1988, day not known", level: 1, count: 1, leaf: true })).toBe(
      "July 1988, day not known",
    );
  });

  it("show the place beside the day", async () => {
    engine.on("filters/list_photo_groups", () => ({
      groups: { items: [{ keys: ["2019-06-14"], label: "14 June 2019", level: 1, count: 3, place: "Venice" }], next_cursor: "", total: 1 },
      photo_count: 3,
    }));
    engine.on("filters/list_viewer_tabs", () => ({
      items: [{ tab_id: 1, title: "All photos", node_ref: "library:all", filter: null, group_by: ["day"], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }],
      next_cursor: "",
      total: 1,
    }));
    render(<App />);
    await waitFor(() => expect(screen.getByText("Friday 14 June 2019")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText("Venice")).toHaveClass("group-place"));
  });
});

describe("sidebar", () => {
  it("names the date levels (level 3 is Not sure, not a second Needs review), with their numbered badges, and counts them in the heading", async () => {
    engine.on("filters/list_tree_nodes", (p) =>
      p.tree === "needs_review"
        ? {
            items: [
              { node_ref: "filter:1", label: "Needs a date", count: 4, has_children: false },
              { node_ref: "filter:2", label: "Level 2 dates", count: 6, has_children: false },
              { node_ref: "filter:3", label: "Level 3 dates", count: 5, has_children: false },
              { node_ref: "filter:7", label: "Problems", count: 3, has_children: false },
              { node_ref: "filter:9", label: "Duplicates", count: 8, has_children: false },
            ],
            next_cursor: "",
            total: 5,
          }
        : { items: [{ node_ref: "library:all", label: "All photos", count: 9, has_children: false }], next_cursor: "", total: 1 },
    );
    render(<App />);
    const quick = await screen.findByRole("button", { name: /Quick review/ });
    expect(quick.querySelector(".level-chip.level-2")).toHaveTextContent("2");
    expect(document.querySelector(".level-chip.level-3")?.closest("button")).toHaveTextContent("Not sure");
    expect(screen.getByRole("button", { name: /Dates that look wrong/ })).toBeInTheDocument();
    const labels = [...document.querySelectorAll(".sidebar .node-text")].map((e) => e.textContent);
    expect(labels.indexOf("Quick review")).toBeLessThan(labels.indexOf("Needs a date"));
    // Duplicates has its own line in Review, not repeated under Needs review
    expect(screen.getAllByRole("button", { name: /^Duplicates/ })).toHaveLength(1);
    expect(screen.getByRole("button", { name: /^Duplicates/ }).closest("ul")?.closest("li")).toBeNull();
    const review = screen.getAllByRole("button", { name: "Review" }).find((b) => b.classList.contains("box-toggle"))!;
    await waitFor(() => expect(review.parentElement?.querySelector(".box-summary")?.textContent).toBe("11"));
  });
});

describe("Issues box", () => {
  const issueDetail = () =>
    detail(photo(4, { date_level: 4, review_status: "Pending", has_issue: true }), { issues: ["dates_disagree", "sidecar_conflict"] });

  it("heads the box with the issue count and n of m, says what is wrong, flags a bad answer and shows another issue", async () => {
    engine.on("review/get_date_review", () => ({
      issue: "dates_disagree",
      question: "Which date is right?",
      why: "The dates found disagree.",
      flags: ["unset_clock"],
      answers: [
        { evidence_id: 1, date: { value: "2019-06-15T10:08:00", precision: "time", source: "folder" }, label: "Folder, and 7 photos beside it", is_suggestion: true },
        { evidence_id: 2, date: { value: "2010-01-01T00:00:00", precision: "time", source: "camera" }, label: "Camera clock", is_suggestion: false },
      ],
    }));
    let stepped = 0;
    render(
      <NoticeProvider>
        <IssuesBox detail={issueDetail()} onChanged={() => undefined} onNext={() => undefined} nav={{ at: 4, total: 13, prev: () => undefined, next: () => stepped++ }} />
      </NoticeProvider>,
    );
    const box = screen.getByRole("region", { name: "Issues" });
    expect(box).toHaveTextContent("2 issues to fix");
    expect(box).toHaveTextContent("4 of 13");
    expect(box).toHaveClass("red");
    expect(await within(box).findByText("The dates disagree")).toBeInTheDocument();
    expect(within(box).getByText("Which date is right?")).toBeInTheDocument();
    expect(within(box).getAllByText("Date/time never set").length).toBeGreaterThan(0);
    expect(within(box).getByRole("button", { name: "Use 15 June 2019, 10:08" })).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Next photo with an issue" }));
    expect(stepped).toBe(1);
    fireEvent.click(within(box).getByRole("button", { name: "Show" }));
    expect(within(box).getByText("The photo and its notes file disagree")).toBeInTheDocument();
  });

  it("asks for the date when nothing says when, by day, month or year, or No date", async () => {
    engine.on("review/get_date_review", () => ({ issue: "nothing_says_when", question: "When was it taken?", why: "Nothing gives a date.", flags: [], answers: [] }));
    engine.on("review/set_taken_date", () => ({ changed: 1, failed: [] }));
    render(
      <NoticeProvider>
        <IssuesBox detail={detail(photo(5), { issues: ["no_date"] })} onChanged={() => undefined} onNext={() => undefined} />
      </NoticeProvider>,
    );
    const box = screen.getByRole("region", { name: "Issues" });
    expect(await within(box).findByText("Nothing says when this was taken")).toBeInTheDocument();
    expect(within(box).getByText("Do you know the date?")).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Year" }));
    // the year from the calendar: typed in the year box, then picked
    fireEvent.change(within(box).getByLabelText("Type a year"), { target: { value: "1988" } });
    fireEvent.click(within(within(box).getByRole("grid", { name: "Years" })).getByRole("gridcell", { name: "1988" }));
    expect(within(box).getByLabelText("The date")).toHaveValue("1988");
    fireEvent.click(within(box).getByRole("button", { name: "Use 1988" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toEqual([{ photo_ids: [5], date: { value: "1988", precision: "year" } }]));
    expect(enteredAnswer("month", "1988-07")).toEqual({ value: "1988-07", precision: "month" });
    expect(enteredAnswer("day", "1988-07")).toBeNull();
  });
});

describe("view choices", () => {
  it("say the grouping and order in words, and switch an album's sub-albums", () => {
    expect(viewWords(["city", "day"], false)).toBe("By location, then day, oldest first");
    expect(viewWords([], true)).toBe("No groups, newest first");
    const album = makeFilter([{ type: "rule", kind: "in_album", album_ids: [3], include_sub_albums: true }]);
    expect(subAlbumsOf(album)).toBe(true);
    expect(subAlbumsOf(withSubAlbums(album, false))).toBe(false);
    expect(subAlbumsOf(makeFilter([{ type: "rule", kind: "favourite" }]))).toBeNull();
  });
});

describe("large view", () => {
  it("shows the title, date and place, the issue as a button, and C opens Correct date in the details", async () => {
    engine.on("filters/get_photo", (p) =>
      p.photo_id === 2
        ? detail(photo(2, { has_issue: true }), { title: "Farmhouse at sunset", issues: ["unset_clock"] })
        : detail(photo(p.photo_id as number)),
    );
    engine.on("review/get_date_review", () => ({ issue: "dates_disagree", question: "Which date is right?", why: "", flags: [], answers: [] }));
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(cell(2));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true }));
    });
    const large = await screen.findByRole("dialog", { name: "Large photo view" });
    expect(await within(large).findByText("Farmhouse at sunset")).toBeInTheDocument();
    expect(large).toHaveTextContent("Siena");
    expect(within(large).getByRole("button", { name: /Date\/time never set/ })).toBeInTheDocument();
    // D opens the date choice in the details: this date question has nothing to choose from, so Enter the date
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "d", bubbles: true }));
    });
    const issues = await within(large).findByRole("region", { name: "Issues" });
    expect(await within(issues).findByRole("radio", { name: /Enter the date/ })).toBeChecked();
    expect(within(issues).getByRole("textbox", { name: "The date" })).toBeInTheDocument();
    // the calendar keeps its keys: an arrow moves the day, never to the next photo
    const picker = within(issues).getByRole("textbox", { name: "The date" }).closest<HTMLElement>(".date-picker")!;
    const days = within(picker).getByRole("grid", { name: "Days" });
    const cursor = days.querySelector<HTMLElement>('[data-cursor="true"]')!;
    cursor.focus();
    fireEvent.keyDown(cursor, { key: "ArrowRight" });
    expect(within(large).getByText("Farmhouse at sunset")).toBeInTheDocument();
    expect(within(issues).getByRole("textbox", { name: "The date" })).toBeInTheDocument();
    expect(within(large).queryByRole("button", { name: "Open large" })).toBeNull();
  });
});

describe("several photos chosen", () => {
  it("right-click offers what the old selection bar had, and Correct date sets one date for all of them", async () => {
    engine.on("review/set_taken_date", () => ({ changed: 2, failed: [] }));
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { ctrlKey: true });
    expect(screen.queryByRole("region", { name: "Selection" })).toBeNull();
    fireEvent.contextMenu(cell(2));
    const menu = await screen.findByRole("menu");
    for (const name of [/Favourite/, /Red X/, /Edit/, /Compare/, /Underwater fix/, /Correct date/, /Add to album/, /Delete marked/, /Deselect all/]) {
      expect(within(menu).getByRole("button", { name })).toBeInTheDocument();
    }
    fireEvent.click(within(menu).getByRole("button", { name: /Correct date/ }));
    const pop = await screen.findByRole("dialog", { name: "Correct date for 2 photos" });
    fireEvent.click(within(pop).getByRole("button", { name: "Month" }));
    // drill up to the years from the months, then down: 2019, June
    fireEvent.click(within(pop).getByRole("button", { name: /choose another year/ }));
    fireEvent.change(within(pop).getByLabelText("Type a year"), { target: { value: "2019" } });
    fireEvent.click(within(pop).getByRole("gridcell", { name: "2019" }));
    fireEvent.click(within(pop).getByRole("gridcell", { name: "June 2019" }));
    expect(within(pop).getByLabelText("Correct date")).toHaveValue("2019-06");
    // Esc in the calendar closes the calendar, not the box
    fireEvent.keyDown(within(pop).getByRole("gridcell", { name: "June 2019" }), { key: "Escape" });
    expect(screen.getByRole("dialog", { name: "Correct date for 2 photos" })).toBeInTheDocument();
    fireEvent.click(within(pop).getByRole("button", { name: "Use June 2019 for 2 photos" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toEqual([{ photo_ids: [1, 2], date: { value: "2019-06", precision: "month" } }]));
    const details = screen.getByRole("complementary", { name: "Details" });
    // CC-081: the edits are in the tool bar under the photos now, not in the details panel
    expect(within(details).queryByRole("button", { name: /Underwater fix/ })).toBeNull();
    expect(within(screen.getByRole("toolbar", { name: "Tool bar" })).getByRole("button", { name: /Underwater fix/ })).toBeInTheDocument();
  });
});
