import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FeatureInfo, FilterRule, Holiday, HolidayCalendar, HolidayDate, LibraryHoliday } from "../api/types";
import { RuleEditor } from "../components/RuleEditor";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { sameDayWords, windowWords } from "./HolidaysPage";
import { SettingsWindow, type SettingsPage } from "./SettingsWindow";

let engine: FakeEngine;
let features: FeatureInfo[];
let holidays: Holiday[];
const year = new Date().getFullYear();

function hol(id: number, name: string, extra: Partial<Holiday> = {}): Holiday {
  return {
    holiday_id: id, name, source: "library", library_key: `US:${name}`, country: "US", category: "public", religion: null, month: null, day: null,
    since_year: null, days_before: 0, days_after: 0, start_time: null, name_template: "{name} {year}", default_keywords: [], enabled: true, ...extra,
  };
}

const CALENDARS: HolidayCalendar[] = [
  { calendar: "World", name: "Everywhere", kind: "world", holidays: 7, in_calendar: 1 },
  { calendar: "Jewish", name: "Jewish", kind: "religion", holidays: 9, in_calendar: 0 },
  { calendar: "SE", name: "Sweden", kind: "country", holidays: 28, in_calendar: 0 },
  { calendar: "US", name: "United States", kind: "country", holidays: 24, in_calendar: 1 },
];

beforeEach(() => {
  engine = fakeEngine(3);
  features = [{ feature: "holidays", on: true, name: "Holidays", note: null }];
  holidays = [
    hol(1, "Christmas", { library_key: "Christian:Christmas", country: null, religion: "Christian", category: "religious", days_before: 1, days_after: 1 }),
    hol(2, "Thanksgiving Day", { days_after: 3 }),
    hol(3, "Anna's birthday", { source: "personal", library_key: null, country: null, category: null, month: 6, day: 15, since_year: 1980 }),
  ];
  engine.on("settings/get_features", () => features);
  engine.on("settings/get_key_bindings", () => ({}));
  engine.on("filters/list_holidays", () => ({ items: holidays, next_cursor: "", total: holidays.length }));
  engine.on("filters/list_holiday_dates", () => {
    const d: HolidayDate[] = [
      { holiday_id: 1, year, label: `Christmas ${year}`, start: `${year}-12-24T00:00:00`, end: `${year}-12-26T23:59:59` },
      { holiday_id: 2, year, label: `Thanksgiving Day ${year}`, start: `${year}-11-26T00:00:00`, end: `${year}-11-29T23:59:59` },
      { holiday_id: 3, year, label: `Anna's birthday ${year}`, start: `${year}-06-15T00:00:00`, end: `${year}-06-15T23:59:59` },
    ];
    const items = d.filter((x) => holidays.find((h) => h.holiday_id === x.holiday_id)?.enabled);
    return { items, next_cursor: "", total: items.length };
  });
  engine.on("filters/list_holiday_calendars", () => ({ items: CALENDARS, next_cursor: "", total: CALENDARS.length }));
  engine.on("filters/update_holiday", (p) => {
    holidays = holidays.map((h) => (h.holiday_id === p.holiday_id ? { ...h, ...(p.changes as Partial<Holiday>) } : h));
    return holidays.find((h) => h.holiday_id === p.holiday_id);
  });
});
afterEach(() => engine.restore());

function open(page: SettingsPage = "holidays", onPage: (p: SettingsPage) => void = () => undefined) {
  render(
    <NoticeProvider>
      <SettingsWindow page={page} onPage={onPage} theme={{ choice: "dark", setChoice: () => undefined }} onClose={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("Settings › Holidays", () => {
  it("lists the calendar by date this year, with where each comes from and its window", async () => {
    open();
    const list = await screen.findByLabelText("Your holidays");
    const names = within(list).getAllByText(/Christmas|Thanksgiving Day|Anna's birthday/).map((n) => n.textContent);
    expect(names).toEqual(["Anna's birthday", "Thanksgiving Day", "Christmas"]);
    expect(within(list).getByText(/United States · Thursday 26 November to Sunday 29 November/)).toBeInTheDocument();
    expect(within(list).getByText(/Christian · /)).toBeInTheDocument();
    expect(within(list).getByText(/Your own date, since 1980/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Holidays" })).toHaveAttribute("aria-current", "page");
  });

  it("switches a holiday off and on", async () => {
    open();
    fireEvent.click(await screen.findByRole("switch", { name: "Thanksgiving Day on" }));
    await waitFor(() => expect(engine.callsTo("filters/update_holiday")).toEqual([{ holiday_id: 2, changes: { enabled: false } }]));
    expect(await screen.findByText(/United States · Switched off/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Thanksgiving Day on" })).toHaveAttribute("aria-checked", "false");
  });

  it("changes a holiday's window, explaining a wrong value instead of sending it", async () => {
    open();
    const row = (await screen.findByText("Thanksgiving Day")).closest(".hd-item") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "Change…" }));
    const form = within(row).getByRole("group", { name: "Change Thanksgiving Day" });
    fireEvent.change(within(form).getByLabelText("Days after"), { target: { value: "99" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Days before and after are whole numbers from 0 to 60.")).toBeInTheDocument();
    expect(engine.callsTo("filters/update_holiday")).toEqual([]);
    fireEvent.change(within(form).getByLabelText("Days after"), { target: { value: "2" } });
    fireEvent.change(within(form).getByLabelText("Starts at"), { target: { value: "18:00" } });
    fireEvent.change(within(form).getByLabelText("Name in groups"), { target: { value: "Thanksgiving {year}" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(engine.callsTo("filters/update_holiday")).toEqual([
        { holiday_id: 2, changes: { days_before: 0, days_after: 2, start_time: "18:00", name_template: "Thanksgiving {year}" } },
      ]),
    );
  });

  it("finds holidays by country or religion and adds one", async () => {
    const found: LibraryHoliday[] = [
      { library_key: "Jewish:Hanukkah", name: "Hanukkah", country: null, category: "religious", religion: "Jewish", in_calendar: false },
      { library_key: "Jewish:Passover", name: "Passover", country: null, category: "religious", religion: "Jewish", in_calendar: true },
    ];
    engine.on("filters/find_library_holidays", () => ({ items: found, next_cursor: "", total: found.length }));
    engine.on("filters/add_holiday_from_library", () => hol(9, "Hanukkah"));
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Find" }));
    expect(await screen.findByText(/Type a holiday, a country or a religion first/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search the holidays"), { target: { value: "Hebrew" } });
    const results = await screen.findByLabelText("Holidays found");
    expect(engine.callsTo("filters/find_library_holidays")[0]).toMatchObject({ text: "Hebrew" });
    expect(within(results).getByRole("button", { name: "In your calendar" })).toBeInTheDocument();
    fireEvent.click(within(results).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(engine.callsTo("filters/add_holiday_from_library")).toEqual([{ library_key: "Jewish:Hanukkah" }]));
    expect(await screen.findByText("Hanukkah (Jewish) was added to your calendar.")).toBeInTheDocument();
  });

  it("adds all holidays of a country, and says so when none is chosen", async () => {
    engine.on("filters/add_calendar_holidays", () => ({
      added: [hol(10, "Veterans Day"), hol(11, "Labor Day")],
      already: 1,
      same_days: [
        { library_key: "US:Christmas Day", name: "Christmas Day", same_as: "Christmas" },
        { library_key: "US:New Year's Day", name: "New Year's Day", same_as: "New Year" },
      ],
    }));
    open();
    const add = await screen.findByRole("button", { name: "Add all holidays" });
    fireEvent.click(add);
    expect(await screen.findByText("Choose a country or a religion first.")).toBeInTheDocument();
    const picker = screen.getByLabelText("Country or religion");
    await waitFor(() => expect(within(picker).getByRole("option", { name: "United States" })).toBeInTheDocument());
    fireEvent.change(picker, { target: { value: "US" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Add all holidays of United States" }));
    await waitFor(() => expect(engine.callsTo("filters/add_calendar_holidays")).toEqual([{ calendar: "US", include_optional: true }]));
    expect(
      await screen.findByText(
        "2 holidays of United States were added; 1 was in your calendar already. Christmas Day and New Year's Day were already in your calendar, as Christmas and New Year.",
      ),
    ).toBeInTheDocument();
  });

  it("adds a birthday, checking the day first", async () => {
    engine.on("filters/create_holiday", (p) => ({ ...hol(12, "x"), ...(p.holiday as object) }));
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Add date" }));
    expect(await screen.findByText(/Give the date a name first/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Name of your date"), { target: { value: "Our wedding" } });
    const own = screen.getByRole("region", { name: "Add your own date" });
    fireEvent.change(within(own).getByLabelText("Month"), { target: { value: "2" } });
    fireEvent.change(within(own).getByLabelText("Day of the month"), { target: { value: "30" } });
    fireEvent.click(screen.getByRole("button", { name: "Add date" }));
    expect(await screen.findByText("February has no day 30.")).toBeInTheDocument();
    fireEvent.change(within(own).getByLabelText("Day of the month"), { target: { value: "14" } });
    fireEvent.change(screen.getByLabelText("Since year"), { target: { value: "2004" } });
    fireEvent.click(screen.getByRole("button", { name: "Add date" }));
    await waitFor(() =>
      expect(engine.callsTo("filters/create_holiday")).toEqual([{ holiday: { name: "Our wedding", source: "personal", month: 2, day: 14, since_year: 2004 } }]),
    );
  });

  it("removing a holiday saved filters use names those filters", async () => {
    engine.on("filters/delete_holiday", () => {
      throw new FakeError(409, "CONFLICT", "saved filters use this holiday; change them first", { filters: [4] });
    });
    engine.on("filters/list_saved_filters", () => ({ items: [{ filter_id: 4, name: "Christmas photos", description: null, is_system: false, used_in_count: 0 }], next_cursor: "", total: 1 }));
    open();
    const row = (await screen.findByText("Christmas")).closest(".hd-item") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "Remove" }));
    fireEvent.click(within(within(row).getByRole("group", { name: "Remove Christmas" })).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText(/Christmas is used by the saved filter “Christmas photos”. Change it first, or switch the holiday off instead./)).toBeInTheDocument();
  });

  it("is hidden while the Holidays feature is off, and says how to turn it on when opened", async () => {
    features = [{ feature: "holidays", on: false, name: "Holidays", note: null }];
    engine.on("filters/list_holidays", () => {
      throw new FakeError(409, "NOT_AVAILABLE", "The holidays feature is switched off");
    });
    const onPage = vi.fn();
    open("holidays", onPage);
    expect(await screen.findByText("Holidays is off")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Holidays" })).toBeNull());
    expect(screen.queryByText(/holidays feature/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open Features" }));
    expect(onPage).toHaveBeenCalledWith("features");
  });

  it("adding one holiday that copies one in the calendar says which, in plain words", async () => {
    const found: LibraryHoliday[] = [{ library_key: "US:Christmas Day", name: "Christmas Day", country: "US", category: "public", religion: "Christian", in_calendar: false }];
    engine.on("filters/find_library_holidays", () => ({ items: found, next_cursor: "", total: 1 }));
    engine.on("filters/add_holiday_from_library", () => {
      throw new FakeError(409, "CONFLICT", "Christmas Day falls on the same days as Christmas, which is in your calendar already", {
        library_key: "US:Christmas Day",
        same_as: "Christmas",
      });
    });
    open();
    fireEvent.change(await screen.findByLabelText("Search the holidays"), { target: { value: "Christmas" } });
    fireEvent.click(within(await screen.findByLabelText("Holidays found")).getByRole("button", { name: "Add" }));
    expect(
      await screen.findByText("Christmas Day falls on the same days as Christmas, which is in your calendar already, so it was not added. Remove Christmas first if you want this one instead."),
    ).toBeInTheDocument();
  });

  it("names one left-out holiday on its own", () => {
    expect(sameDayWords([{ library_key: "US:Christmas Day", name: "Christmas Day", same_as: "Christmas" }])).toBe("Christmas Day was already in your calendar, as Christmas.");
  });

  it("puts a window in words", () => {
    expect(windowWords({ holiday_id: 1, year: 2025, label: "", start: "2024-12-31T18:00:00", end: "2025-01-01T23:59:59" })).toBe(
      "from 18:00 on Tuesday 31 December to Wednesday 1 January",
    );
  });
});

describe("the Filter window's Holidays rule", () => {
  it("offers the holidays switched on, and opens the calendar", async () => {
    holidays[1] = { ...holidays[1], enabled: false };
    const menu = vi.fn();
    window.addEventListener("pyphoto:menu", menu);
    const rule: FilterRule = { type: "rule", kind: "holidays", holiday_ids: [] } as FilterRule;
    render(<RuleEditor kind="holidays" rule={rule} onChange={() => undefined} />);
    expect(await screen.findByRole("button", { name: "Christmas" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Thanksgiving/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Edit holiday calendar…" }));
    expect((menu.mock.calls[0][0] as CustomEvent).detail).toBe("settings.holidays");
    window.removeEventListener("pyphoto:menu", menu);
  });
});
