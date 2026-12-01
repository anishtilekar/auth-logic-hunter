import { useCallback, useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "alh-theme";

function initialTheme(): Theme {
  const stored = localStorage.getItem(KEY);
  if (stored === "light" || stored === "dark") return stored;
  return window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

/** index.html applies the stored theme before first paint; this keeps it in sync after. */
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    localStorage.setItem(KEY, theme);
  }, [theme]);
  const toggle = useCallback(
    () => setTheme((t) => (t === "dark" ? "light" : "dark")),
    [],
  );
  return { theme, toggle };
}

export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title
      ? `${title} · Auth-Logic Hunter`
      : "Auth-Logic Hunter";
  }, [title]);
}
