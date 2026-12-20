/**
 * Theme choice: Match the system (the default), Dark or Light, kept per device (D-22, state/choices.ts),
 * not in the shared database. "system" follows the computer's setting and switches when it does.
 * public/boot.js sets the same theme before the page draws; a change in one window reaches the others.
 */
import { useCallback, useEffect, useState } from "react";
import { keepChoice, readChoice, useChoiceElsewhere } from "../state/choices";

export type ThemeChoice = "system" | "dark" | "light";
export const THEME_KEY = "pyphoto.theme";

export function readThemeChoice(): ThemeChoice {
  const v = readChoice(THEME_KEY);
  return v === "dark" || v === "light" ? v : "system";
}

function systemTheme(): "dark" | "light" {
  if (typeof window === "undefined" || !window.matchMedia) return "dark";
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function resolveTheme(choice: ThemeChoice): "dark" | "light" {
  return choice === "system" ? systemTheme() : choice;
}

export function useTheme(): { choice: ThemeChoice; theme: "dark" | "light"; setChoice: (c: ThemeChoice) => void } {
  const [choice, setChoiceState] = useState<ThemeChoice>(readThemeChoice);
  const [theme, setTheme] = useState<"dark" | "light">(() => resolveTheme(readThemeChoice()));

  useEffect(() => {
    setTheme(resolveTheme(choice));
    if (choice !== "system" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    const onChange = () => setTheme(systemTheme());
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, [choice]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useChoiceElsewhere(THEME_KEY, () => setChoiceState(readThemeChoice()));

  const setChoice = useCallback((c: ThemeChoice) => {
    keepChoice(THEME_KEY, c);
    setChoiceState(c);
  }, []);

  return { choice, theme, setChoice };
}
