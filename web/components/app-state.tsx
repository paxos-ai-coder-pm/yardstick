"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { Toaster } from "sonner";

type Source = "demo" | "live" | "imported";
type Theme = "dark" | "light";

interface AppState {
  source: Source;
  setSource: (s: Source) => void;
  theme: Theme;
  toggleTheme: () => void;
  collapsed: boolean;
  setCollapsed: (c: boolean) => void;
}

const Ctx = createContext<AppState | null>(null);

export function AppStateProvider({ children }: { children: React.ReactNode }) {
  const [source, setSourceState] = useState<Source>("demo");
  const [theme, setTheme] = useState<Theme>("dark");
  const [collapsed, setCollapsedState] = useState(false);

  useEffect(() => {
    const s = localStorage.getItem("ys.source") as Source | null;
    const t = localStorage.getItem("ys.theme") as Theme | null;
    if (s === "demo" || s === "live" || s === "imported") setSourceState(s);
    if (t === "dark" || t === "light") setTheme(t);
    setCollapsedState(localStorage.getItem("ys.collapsed") === "1");
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.style.colorScheme = theme;
  }, [theme]);

  const setSource = useCallback((s: Source) => {
    setSourceState(s);
    localStorage.setItem("ys.source", s);
  }, []);
  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const n = t === "dark" ? "light" : "dark";
      localStorage.setItem("ys.theme", n);
      return n;
    });
  }, []);
  const setCollapsed = useCallback((c: boolean) => {
    setCollapsedState(c);
    localStorage.setItem("ys.collapsed", c ? "1" : "0");
  }, []);

  return <Ctx.Provider value={{ source, setSource, theme, toggleTheme, collapsed, setCollapsed }}>{children}</Ctx.Provider>;
}

export function ThemedToaster() {
  const { theme } = useAppState();
  return <Toaster theme={theme} position="bottom-right" richColors closeButton />;
}

export function useAppState() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAppState outside provider");
  return v;
}
