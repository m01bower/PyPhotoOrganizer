import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { DateUnknown } from "../api/types";
import { UNKNOWN_WORDS } from "../api/filters";
import { DatePicker, type DatePrecision } from "../components/DatePicker";

function Picker() {
  const [unknown, setUnknown] = useState<DateUnknown | null>(null);
  const [precision, setPrecision] = useState<DatePrecision>("day");
  const [value, setValue] = useState("1960-05-04");
  return (
    <>
      <DatePicker precision={precision} value={value} onChange={(v, p) => { setValue(v); setPrecision(p); }}
        unknown={unknown} onUnknown={setUnknown} />
      <output data-testid="answer">{unknown ?? "a date"}</output>
    </>
  );
}

describe("Date unknown, decided (CC-082)", () => {
  it("is a fourth choice that asks About when?, and Day brings the date back", () => {
    render(<Picker />);
    fireEvent.click(screen.getByRole("button", { name: "Date unknown" }));
    expect(screen.getByText("About when?")).toBeTruthy();
    expect(screen.getByTestId("answer").textContent).toBe("before_1950");
    fireEvent.click(screen.getByRole("radio", { name: /Before 1900/ }));
    expect(screen.getByTestId("answer").textContent).toBe("before_1900");
    fireEvent.click(screen.getByRole("radio", { name: /No idea at all/ }));
    expect(screen.getByTestId("answer").textContent).toBe("no_idea");
    fireEvent.click(screen.getByRole("button", { name: "Day" }));
    expect(screen.getByTestId("answer").textContent).toBe("a date");
  });

  it("is said in plain words in the right panel", () => {
    expect(UNKNOWN_WORDS.before_1950).toBe("Date unknown — old photo (before 1950), decided");
  });
});
