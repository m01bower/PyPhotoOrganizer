/**
 * Theme choice: Match the system (the default), Dark or Light, kept per device (D-22), so it is
 * stored in this browser, not in the shared database. "system" follows the computer's setting
 * and switches when it does.
 */
import { useCallback, useEffect, useState } from "react";

export type ThemeChoice = "system" | "dark" | "light";
export const THEME_KEY = "pyphoto.theme";

export function readThemeChoice(): ThemeChoice {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "dark" || v === "light" ? v : "system";
  } catch {
    return "system";
  }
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

  const setChoice = useCallback((c: ThemeChoice) => {
    try {
      localStorage.setItem(THEME_KEY, c);
    } catch {
      /* private mode: the choice lasts this visit */
    }
    setChoiceState(c);
  }, []);

  return { choice, theme, setChoice };
}
