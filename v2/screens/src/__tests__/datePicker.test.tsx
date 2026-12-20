/**
 * The shared date picker: Day, Month or Year; a calendar that drills down from years to months to
 * days and back up; a typed date kept in step; its limits (1800 to next year); and keys that stay in
 * the picker.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { DatePicker, FIRST_YEAR, lastYear, readDate, type DatePrecision } from "../components/DatePicker";

describe("the typed date's box", () => {
  it("always has room for a whole date, on a line of its own when the panel is narrow (F6)", () => {
    const css = readFileSync(join(process.cwd(), "src", "styles.css"), "utf8");
    const box = css.match(/\.date-picker \.input\.dp-text \{([^}]*)\}/)![1];
    expect(Number(box.match(/min-width: (\d+)ch/)![1])).toBeGreaterThanOrEqual(13);   // "2019-06-16" is 10
    expect(css.match(/\.dp-line \{([^}]*)\}/)![1]).toContain("flex-wrap: wrap");
  });
});

function Harness({ start = "", exact = "day", near, onSeen, onSubmit, onCancel }: {
  start?: string;
  exact?: DatePrecision;
  near?: string;
  onSeen?: (v: string, p: DatePrecision) => void;
  onSubmit?: () => void;
  onCancel?: () => void;
}) {
  const [value, setValue] = useState(start);
  const [precision, setPrecision] = useState<DatePrecision>(exact);
  return (
    <>
      <DatePicker
        precision={precision}
        value={value}
        near={near}
        onChange={(v, p) => {
          setValue(v);
          setPrecision(p);
          onSeen?.(v, p);
        }}
        onSubmit={onSubmit}
        onCancel={onCancel}
      />
      <output aria-label="Result">{`${precision}:${value}`}</output>
    </>
  );
}

const result = () => screen.getByLabelText("Result").textContent;
const grid = () => screen.getByRole("grid");
const exactness = (name: string) => within(screen.getByRole("group", { name: "How exact" })).getByRole("button", { name });

describe("date picker", () => {
  it("reads a typed date within the years allowed", () => {
    expect(readDate("2019-06-16")).toEqual({ value: "2019-06-16", precision: "day" });
    expect(readDate("2019-6-1")).toEqual({ value: "2019-06-01", precision: "day" });
    expect(readDate("2019-06")).toEqual({ value: "2019-06", precision: "month" });
    expect(readDate("2019")).toEqual({ value: "2019", precision: "year" });
    expect(readDate("2019-02-30")).toBeNull();
    expect(readDate("2019-13")).toBeNull();
    expect(readDate(String(FIRST_YEAR - 1))).toBeNull();
    expect(readDate(String(lastYear() + 1))).toBeNull();
    expect(readDate(String(FIRST_YEAR))).not.toBeNull();
    expect(readDate(String(lastYear()))).not.toBeNull();
  });

  it("with no date opens on the years near this year; pages a decade at a time", () => {
    render(<Harness exact="year" />);
    expect(grid()).toHaveAccessibleName("Years");
    const year = new Date().getFullYear();
    expect(within(grid()).getByRole("gridcell", { name: String(year) })).toBeInTheDocument();
    const decade = Math.floor(year / 10) * 10;
    expect(screen.getByText(`${decade} – ${decade + 9}`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Earlier years" }));
    fireEvent.click(screen.getByRole("button", { name: "Earlier years" }));
    expect(screen.getByText(`${decade - 20} – ${decade - 11}`)).toBeInTheDocument();
    fireEvent.click(within(grid()).getByRole("gridcell", { name: String(decade - 15) }));
    expect(result()).toBe(`year:${decade - 15}`);
    expect(screen.getByLabelText("The date")).toHaveValue(String(decade - 15));
  });

  it("opens near the photo's own date", () => {
    render(<Harness exact="month" near="1987-08-14T10:00:00" />);
    expect(grid()).toHaveAccessibleName("Months");
    expect(screen.getByRole("button", { name: "1987, choose another year" })).toBeInTheDocument();
  });

  it("a month: a year picked drills down to the months, and the month gives YYYY-MM", () => {
    const seen = vi.fn();
    render(<Harness exact="month" onSeen={seen} />);
    expect(grid()).toHaveAccessibleName("Years"); // nothing to start from: the year first
    fireEvent.change(screen.getByLabelText("Type a year"), { target: { value: "1988" } });
    fireEvent.click(within(grid()).getByRole("gridcell", { name: "1988" }));
    expect(grid()).toHaveAccessibleName("Months");
    fireEvent.click(within(grid()).getByRole("gridcell", { name: /^July 1988$/ }));
    expect(result()).toBe("month:1988-07");
    expect(seen).toHaveBeenLastCalledWith("1988-07", "month");
  });

  it("a day: drills up to the years from the heading and back down in three clicks, giving YYYY-MM-DD", () => {
    render(<Harness start="2019-06-16" exact="day" />);
    expect(grid()).toHaveAccessibleName("Days");
    expect(within(grid()).getByRole("gridcell", { name: /16/, selected: true })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "2019, choose another year" }));
    expect(grid()).toHaveAccessibleName("Years");
    fireEvent.click(screen.getByRole("button", { name: "Earlier years" }));
    fireEvent.click(within(grid()).getByRole("gridcell", { name: "2005" }));
    expect(grid()).toHaveAccessibleName("Months");
    fireEvent.click(within(grid()).getByRole("gridcell", { name: /^March 2005$/ }));
    expect(grid()).toHaveAccessibleName("Days");
    expect(result()).toBe("day:2019-06-16"); // nothing changes until the day is picked
    fireEvent.click(within(grid()).getAllByRole("gridcell").find((c) => c.textContent === "9")!);
    expect(result()).toBe("day:2005-03-09");
    expect(screen.getByLabelText("The date")).toHaveValue("2005-03-09");
    // the month name opens the months of that year
    fireEvent.click(screen.getByRole("button", { name: /^March, choose another month$/ }));
    expect(grid()).toHaveAccessibleName("Months");
  });

  it("typing a date moves the calendar there and sets how exact it is", () => {
    render(<Harness exact="day" />);
    const box = screen.getByLabelText("The date");
    fireEvent.change(box, { target: { value: "1994" } });
    expect(result()).toBe("year:1994");
    expect(exactness("Year")).toHaveAttribute("aria-pressed", "true");
    fireEvent.change(box, { target: { value: "1994-0" } });
    expect(result()).toBe("year:"); // not a whole date yet
    fireEvent.change(box, { target: { value: "1994-02" } });
    expect(result()).toBe("month:1994-02");
    expect(grid()).toHaveAccessibleName("Months");
    fireEvent.change(box, { target: { value: "1994-02-28" } });
    expect(result()).toBe("day:1994-02-28");
    expect(within(grid()).getByRole("gridcell", { selected: true })).toHaveTextContent("28");
  });

  it("switching to a coarser exactness keeps the date's year or month; a finer one asks again", () => {
    render(<Harness start="2019-06-16" exact="day" />);
    fireEvent.click(exactness("Month"));
    expect(result()).toBe("month:2019-06");
    fireEvent.click(exactness("Year"));
    expect(result()).toBe("year:2019");
    fireEvent.click(exactness("Day"));
    expect(result()).toBe("day:");
    expect(grid()).toHaveAccessibleName("Days");
  });

  it("keeps to 1800 to next year and says so", () => {
    render(<Harness exact="year" />);
    fireEvent.change(screen.getByLabelText("Type a year"), { target: { value: "1799" } });
    expect(screen.getByText(`Choose a year from ${FIRST_YEAR} to ${lastYear()}.`)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Type a year"), { target: { value: "1805" } });
    expect(screen.queryByText(/Choose a year from/)).toBeNull();
    expect(within(grid()).queryByRole("gridcell", { name: "1799" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Earlier years" }));
    expect(screen.getByText(/Choose a year from/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("The date"), { target: { value: String(lastYear() + 1) } });
    expect(result()).toBe("year:");
    expect(screen.getByText(/Choose a year from/)).toBeInTheDocument();
  });

  it("arrows move, Page Down pages, Enter picks, Esc closes; keys never leave the picker", () => {
    const below = vi.fn();
    window.addEventListener("keydown", below);
    const cancel = vi.fn();
    try {
      render(<Harness start="2019-06" exact="month" onCancel={cancel} />);
      const june = within(grid()).getByRole("gridcell", { name: /^June 2019$/ });
      june.focus();
      fireEvent.keyDown(june, { key: "ArrowRight" });
      expect(document.activeElement).toHaveAccessibleName("July 2019");
      fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
      expect(document.activeElement).toHaveAccessibleName("November 2019");
      fireEvent.keyDown(document.activeElement!, { key: "PageDown" });
      expect(document.activeElement).toHaveAccessibleName("November 2020");
      fireEvent.keyDown(document.activeElement!, { key: "Enter" });
      expect(result()).toBe("month:2020-11");
      fireEvent.keyDown(document.activeElement!, { key: "Escape" });
      expect(screen.queryByRole("grid")).toBeNull();
      expect(document.activeElement).toBe(screen.getByLabelText("The date"));
      expect(cancel).not.toHaveBeenCalled();
      fireEvent.keyDown(document.activeElement!, { key: "Escape" });
      expect(cancel).toHaveBeenCalledTimes(1);
      expect(below).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: "Show the calendar" }));
      expect(grid()).toHaveAccessibleName("Months");
    } finally {
      window.removeEventListener("keydown", below);
    }
  });

  it("Enter in the text box uses the date", () => {
    const submit = vi.fn();
    render(<Harness exact="day" onSubmit={submit} />);
    const box = screen.getByLabelText("The date");
    fireEvent.change(box, { target: { value: "2001-09-02" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(submit).toHaveBeenCalledTimes(1);
    expect(result()).toBe("day:2001-09-02");
  });
});
