/**
 * The close button every window shares (operator, 2026-12-18: "The little X to close windows is
 * weirdly small ... I am hoping 70 year olds will use this app"): one big X, named Close, at the top
 * right of each header; the small X's that take one thing off stay as they are.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { CloseButton } from "../components/CloseButton";
import { Modal } from "../components/Dialogs";

const SRC = resolve(__dirname, "..");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return n === "__tests__" || n === "test" ? [] : sources(p);
    return /\.tsx$/.test(n) && !/\.test\.tsx$/.test(n) ? [p] : [];
  });
}

describe("CloseButton", () => {
  it("is named Close, says Esc in its tooltip and draws a big X", () => {
    render(<CloseButton onClose={() => undefined} />);
    const b = screen.getByRole("button", { name: "Close" });
    expect(b).toHaveClass("close-btn");
    expect(b).toHaveAttribute("title", "Close (Esc)");
    const svg = b.querySelector("svg")!;
    expect(svg.getAttribute("width")).toBe("22");
    expect(svg).toHaveAttribute("aria-hidden", "true");
  });

  it("keeps a window's own name and leaves Esc out when Esc does not close it", () => {
    render(<CloseButton onClose={() => undefined} label="Close Settings" esc={false} />);
    const b = screen.getByRole("button", { name: "Close Settings" });
    expect(b).toHaveAttribute("title", "Close");
  });

  it("closes on a click", () => {
    const onClose = vi.fn();
    render(<CloseButton onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("takes the keyboard focus with Tab and closes with Enter", async () => {
    const onClose = vi.fn();
    render(
      <>
        <input aria-label="before" />
        <CloseButton onClose={onClose} />
      </>,
    );
    const user = userEvent.setup();
    screen.getByLabelText("before").focus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("is the close of every dialog", () => {
    render(
      <Modal title="Test" onClose={() => undefined}>
        body
      </Modal>,
    );
    expect(screen.getByRole("button", { name: "Close" })).toHaveClass("close-btn");
  });

  it("is styled big: a 40px target and a focus ring from the tokens", () => {
    const css = readFileSync(join(SRC, "styles.css"), "utf8");
    expect(css).toMatch(/--close-size:\s*40px/);
    expect(css).toMatch(/\.close-btn\s*\{[^}]*width:\s*var\(--close-size\)[^}]*height:\s*var\(--close-size\)/);
    expect(css).toMatch(/\.close-btn:focus-visible\s*\{[^}]*outline:\s*3px solid var\(--focus\)/);
  });

  it("no window draws its own small close X any more", () => {
    const offenders = sources(SRC).filter((p) => {
      const s = readFileSync(p, "utf8");
      return /<button[^>]*aria-label="Close[^"]*"[^>]*>\s*(<X\b|×)/.test(s);
    });
    expect(offenders).toEqual([]);
  });
});
