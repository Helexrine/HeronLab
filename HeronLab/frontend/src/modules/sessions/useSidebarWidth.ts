import { useEffect, useRef, useState } from "react";
import type React from "react";
import { clampSidebarWidth } from "../../settings/appSettings";

const STORAGE_KEY = "heron.sessionsSidebar.v1";
const DEFAULT_WIDTH = 320;

interface SidebarPrefs {
  width: number;
  collapsed: boolean;
}

function loadPrefs(): SidebarPrefs {
  try {
    const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || "{}");
    return {
      width: typeof stored?.width === "number" ? clampSidebarWidth(stored.width) : DEFAULT_WIDTH,
      collapsed: stored?.collapsed === true,
    };
  } catch {
    return { width: DEFAULT_WIDTH, collapsed: false };
  }
}

/** Width and collapsed state of the page's sidebar, changed by dragging and kept across visits. */
export function useSidebarWidth() {
  const [prefs, setPrefs] = useState<SidebarPrefs>(loadPrefs);
  const [resizing, setResizing] = useState(false);
  const sidebarRef = useRef<HTMLElement | null>(null);
  const stopRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch {
      // ignore storage errors
    }
  }, [prefs]);

  useEffect(() => () => stopRef.current?.(), []);

  const startResize = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    stopRef.current?.();
    const startX = e.clientX;
    const startWidth = sidebarRef.current?.getBoundingClientRect().width ?? prefs.width;
    const onMove = (ev: MouseEvent) => {
      const width = clampSidebarWidth(startWidth + (ev.clientX - startX));
      setPrefs((prev) => (prev.width === width ? prev : { ...prev, width }));
    };
    const stop = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", stop);
      window.removeEventListener("blur", stop);
      stopRef.current = null;
      setResizing(false);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", stop);
    window.addEventListener("blur", stop);
    stopRef.current = stop;
    setResizing(true);
  };

  const toggleCollapsed = () => setPrefs((prev) => ({ ...prev, collapsed: !prev.collapsed }));

  return { ...prefs, resizing, sidebarRef, startResize, toggleCollapsed };
}
