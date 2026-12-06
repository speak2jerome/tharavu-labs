// How the Studio looks for this reader, kept in this browser: simple or advanced, text size, less motion, less
// transparency. Applied to <html> as a zoom and classes (index.css), so every component follows.
import { useEffect, useState } from "react";

export type UiPrefs = { mode: "simple" | "advanced"; zoom: number; reduceMotion: boolean; reduceTransparency: boolean };
const KEY = "tharavu.ui";
export const ZOOMS = [0.9, 1, 1.1, 1.25] as const;

function initial(): UiPrefs {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<UiPrefs> | null;
    if (saved) return { mode: saved.mode === "simple" ? "simple" : "advanced", zoom: ZOOMS.includes(saved.zoom as never) ? saved.zoom! : 1,
      reduceMotion: !!saved.reduceMotion, reduceTransparency: !!saved.reduceTransparency };
  } catch { /* nothing saved, or something unreadable */ }
  // someone who has used the Studio before keeps every panel in view; a first visit starts simple
  return { mode: localStorage.getItem("tharavu.session") ? "advanced" : "simple", zoom: 1, reduceMotion: false, reduceTransparency: false };
}

let current: UiPrefs = initial();
const listeners = new Set<(p: UiPrefs) => void>();

export function apply(p: UiPrefs): void {
  const root = document.documentElement;
  root.style.setProperty("--ui-zoom", String(p.zoom));
  root.classList.toggle("reduce-motion", p.reduceMotion);
  root.classList.toggle("reduce-transparency", p.reduceTransparency);
}

export function setPrefs(patch: Partial<UiPrefs>): void {
  current = { ...current, ...patch };
  localStorage.setItem(KEY, JSON.stringify(current));
  apply(current);
  listeners.forEach((l) => l(current));
}

export function usePrefs(): [UiPrefs, (patch: Partial<UiPrefs>) => void] {
  const [p, setP] = useState(current);
  useEffect(() => { listeners.add(setP); return () => { listeners.delete(setP); }; }, []);
  return [p, setPrefs];
}

if (typeof document !== "undefined") apply(current);
