import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type QuizAnswerCheckResult,
  type QuizDeckSummary,
  type QuizItemRecord,
  type QuizReviewQueueEntry,
} from "../../../api";
import { hostBridge } from "../../../api/hostBridge";
import { useI18n } from "../../../i18n";
import {
  cleanAssetRelPath,
  encodeAssetRelPath,
  sanitizeSvgString,
} from "../components/quizAssetUtils";

export interface SvgMapPlayerProps {
  deck: QuizDeckSummary;
  mode: "quiz" | "anki";
  items: QuizItemRecord[];
  enrolledItemIds: Set<string>;
  // Anki props (used when mode === "anki")
  currentDueEntry?: QuizReviewQueueEntry | null;
  ankiRevealed?: boolean;
  ankiBusy?: boolean;
  onRevealAnki?: () => void;
  onRateAnki?: (rating: number) => void;
  onRetireAnki?: () => void;
  // Shared callbacks
  defaultShuffle?: boolean;
  autoAdvanceOnLocateCorrect?: boolean;
  onEnrollItem: (itemId: string) => void;
  onOpenCard: (cardId: string) => void;
  onRecordAttempt: (
    score: number,
    total: number,
    durationSec: number,
    detail: Record<string, unknown>
  ) => Promise<void>;
  onItemsChanged: () => void;
  onUnlockCard?: (unlocked: boolean) => void;
}

type QuizSubMode = "type_to_fill" | "click_to_locate";
type RegionVisualState = "default" | "matched" | "target" | "wrong" | "missed";
type RatingKey = "again" | "hard" | "good" | "easy";

const RATING_OPTIONS: Array<{ key: RatingKey; rating: number; shortcut: number }> = [
  { key: "again", rating: 1, shortcut: 1 },
  { key: "hard", rating: 2, shortcut: 2 },
  { key: "good", rating: 3, shortcut: 3 },
  { key: "easy", rating: 4, shortcut: 4 },
];

const SHAPE_SELECTOR = "path, polygon, polyline, rect, circle, ellipse";
const MIN_ZOOM = 0.5;
const MAX_ZOOM = 16;
const ZOOM_STEP = 0.25;
const DRAG_THRESHOLD_PX = 8;
const MICRO_REGION_THRESHOLD = 16;
const MICRO_HIT_RADIUS = 10;
const AUTO_ADVANCE_DELAY_MS = 420;
const SVG_NS = "http://www.w3.org/2000/svg";

const SCOPED_MAP_CSS = `
:root,
[data-theme="night"] {
  --map-region-default: #33518c;
  --map-region-stroke: #020617;
  --map-region-hover: #4f78c4;
}
:root[data-theme="day"] {
  --map-region-default: #cbd5e1;
  --map-region-stroke: #334155;
  --map-region-hover: #93c5fd;
}
.heron-svg-map-canvas {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  transform-origin: center center;
  user-select: none;
}
.heron-svg-map-canvas svg {
  width: 100%;
  height: 100%;
  max-width: 100%;
  max-height: 100%;
  display: block;
}
.heron-svg-map-canvas [data-heron-region="1"] {
  transition: fill 0.14s ease, stroke 0.14s ease, opacity 0.14s ease;
}
.heron-svg-map-canvas [data-heron-clickable="1"] {
  cursor: pointer;
}
.heron-svg-map-canvas [data-heron-state="default"] {
  fill: var(--map-region-default);
  stroke: var(--map-region-stroke);
  stroke-width: 0.6;
}
.heron-svg-map-canvas [data-heron-clickable="1"][data-heron-state="default"]:hover {
  fill: var(--map-region-hover);
}
.heron-svg-map-canvas [data-heron-state="matched"] {
  fill: #22c55e !important;
  stroke: #14532d !important;
  stroke-width: 0.9;
}
.heron-svg-map-canvas [data-heron-state="target"] {
  fill: var(--color-accent) !important;
  stroke: var(--color-border) !important;
  stroke-width: 1.2;
}
.heron-svg-map-canvas [data-heron-state="wrong"] {
  fill: #ef4444 !important;
  stroke: #7f1d1d !important;
  stroke-width: 1.1;
}
.heron-svg-map-canvas [data-heron-state="missed"] {
  fill: #f59e0b !important;
  stroke: #78350f !important;
  stroke-width: 0.9;
}
.heron-svg-map-canvas .quiz-map-micro-hit {
  transition: fill 0.14s ease, stroke 0.14s ease, opacity 0.14s ease;
  opacity: 0;
  pointer-events: none;
}
.heron-svg-map-canvas svg[data-heron-view="quiz"][data-heron-mode="click_to_locate"] .quiz-map-micro-hit {
  opacity: 1;
  pointer-events: all;
  cursor: pointer;
}
.heron-svg-map-canvas svg[data-heron-view="quiz"][data-heron-mode="click_to_locate"] .quiz-map-micro-hit[data-heron-state="default"] {
  fill: rgba(56, 189, 248, 0.22);
  stroke: #0284c7;
  stroke-width: 1;
  stroke-dasharray: 2 2;
}
.heron-svg-map-canvas svg[data-heron-view="quiz"][data-heron-mode="click_to_locate"] .quiz-map-micro-hit[data-heron-clickable="1"][data-heron-state="default"]:hover {
  fill: rgba(255, 195, 0, 0.48) !important;
  stroke: #ffc300 !important;
  stroke-width: 1.6;
  stroke-dasharray: none;
}
.heron-svg-map-canvas svg[data-heron-view="quiz"][data-heron-mode="type_to_fill"] .quiz-map-micro-hit[data-heron-clickable="1"] {
  opacity: 0.85;
  pointer-events: all;
  cursor: pointer;
}
.heron-svg-map-canvas svg[data-heron-view="anki"] .quiz-map-micro-hit[data-heron-state="target"] {
  opacity: 0.9;
  pointer-events: none;
}
`;

function normalizeText(raw: string): string {
  return raw
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/['’`\-.,;:!?()[\]{}]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function getItemRegionIds(item: QuizItemRecord): string[] {
  const result: string[] = [];
  const seen = new Set<string>();
  const push = (val: unknown) => {
    if (typeof val !== "string") return;
    const trimmed = val.trim();
    if (!trimmed) return;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    result.push(trimmed);
  };
  const payload = item.payload || {};
  if (Array.isArray(payload.region_ids)) {
    for (const entry of payload.region_ids) push(entry);
  }
  push(payload.region_id);
  return result;
}

function shuffleItems<T>(list: T[]): T[] {
  const copy = [...list];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

function formatDuration(sec: number): string {
  const clamped = Math.max(0, Math.floor(sec));
  const m = Math.floor(clamped / 60);
  const s = clamped % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function applyStateToElement(el: Element, state: RegionVisualState, clickable: boolean): void {
  const targets: Element[] = [el, ...Array.from(el.querySelectorAll(SHAPE_SELECTOR))];
  for (const node of targets) {
    node.setAttribute("data-heron-region", "1");
    node.setAttribute("data-heron-state", state);
    if (clickable) {
      node.setAttribute("data-heron-clickable", "1");
    } else {
      node.removeAttribute("data-heron-clickable");
    }
  }
}

interface EditorRowState {
  prompt: string;
  answer_canonical: string;
  aliasesText: string;
  region_id: string;
}

function toEditorRow(item: QuizItemRecord): EditorRowState {
  const regions = getItemRegionIds(item);
  return {
    prompt: item.prompt,
    answer_canonical: item.answer_canonical,
    aliasesText: item.aliases.join(", "),
    region_id: regions[0] || "",
  };
}

export const SvgMapPlayer: React.FC<SvgMapPlayerProps> = ({
  deck,
  mode,
  items,
  enrolledItemIds,
  currentDueEntry = null,
  ankiRevealed = false,
  ankiBusy = false,
  onRevealAnki,
  onRateAnki,
  onRetireAnki,
  defaultShuffle,
  autoAdvanceOnLocateCorrect,
  onEnrollItem,
  onOpenCard,
  onRecordAttempt,
  onItemsChanged,
  onUnlockCard,
}) => {
  const { t } = useI18n();
  const tr = useCallback(
    (key: string, fallback: string) => {
      const value = (t as (k: string) => string)(key);
      return value && value !== key ? value : fallback;
    },
    [t]
  );

  // SVG loading & container refs
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const svgContainerRef = useRef<HTMLDivElement | null>(null);
  const svgElRef = useRef<SVGSVGElement | null>(null);
  const [svgLoading, setSvgLoading] = useState(false);
  const [svgError, setSvgError] = useState("");
  const [svgVersion, setSvgVersion] = useState(0);

  // Zoom / Pan state
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{
    active: boolean;
    moved: boolean;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
  }>({ active: false, moved: false, startX: 0, startY: 0, originX: 0, originY: 0 });

  // Quiz state
  const [subMode, setSubMode] = useState<QuizSubMode>("type_to_fill");
  const [typeInput, setTypeInput] = useState("");
  const [typeBusy, setTypeBusy] = useState(false);
  const [typeFeedback, setTypeFeedback] = useState<{ kind: "ok" | "warn" | "error"; text: string } | null>(null);
  const [matchedIds, setMatchedIds] = useState<Set<string>>(new Set());
  const [missedIds, setMissedIds] = useState<Set<string>>(new Set());
  const [gaveUp, setGaveUp] = useState(false);
  const [selectedItemId, setSelectedItemId] = useState<string>("");
  // F5: Lazy timer (starts only when the first answer is submitted, right or wrong)
  const [elapsedSec, setElapsedSec] = useState(0);
  const [timerRunning, setTimerRunning] = useState(false);
  const roundStartRef = useRef<number | null>(null);
  const attemptRecordedRef = useRef(false);
  const typeInputRef = useRef<HTMLInputElement | null>(null);
  const autoAdvanceTimerRef = useRef<number | null>(null);

  // N3: Settings fallback when props are omitted
  const [localDefaultShuffle, setLocalDefaultShuffle] = useState<boolean>(true);
  const [localAutoAdvance, setLocalAutoAdvance] = useState<boolean>(true);

  useEffect(() => {
    if (defaultShuffle !== undefined && autoAdvanceOnLocateCorrect !== undefined) {
      return;
    }
    let cancelled = false;
    api
      .getQuizSettings()
      .then((cfg) => {
        if (cancelled) return;
        setLocalDefaultShuffle(cfg.default_shuffle);
        setLocalAutoAdvance(cfg.auto_advance_on_locate_correct);
      })
      .catch(() => {
        // Keep defaults (true)
      });
    return () => {
      cancelled = true;
    };
  }, [defaultShuffle, autoAdvanceOnLocateCorrect]);

  const effectiveDefaultShuffle = defaultShuffle ?? localDefaultShuffle;
  const effectiveAutoAdvance = autoAdvanceOnLocateCorrect ?? localAutoAdvance;

  // click_to_locate state
  const [locateOrder, setLocateOrder] = useState<QuizItemRecord[]>([]);
  const [locateIndex, setLocateIndex] = useState(0);
  const [locateShuffle, setLocateShuffle] = useState<boolean>(effectiveDefaultShuffle);
  const shuffleTouchedRef = useRef(false);
  const [locateResult, setLocateResult] = useState<QuizAnswerCheckResult | null>(null);
  const [locateClickedRegion, setLocateClickedRegion] = useState<string>("");
  const [locateBusy, setLocateBusy] = useState(false);
  const [locateCorrectIds, setLocateCorrectIds] = useState<Set<string>>(new Set());
  const [locateWrongIds, setLocateWrongIds] = useState<Set<string>>(new Set());
  const [locateFinished, setLocateFinished] = useState(false);

  const clearAutoAdvanceTimer = useCallback(() => {
    if (autoAdvanceTimerRef.current !== null) {
      window.clearTimeout(autoAdvanceTimerRef.current);
      autoAdvanceTimerRef.current = null;
    }
  }, []);

  useEffect(() => clearAutoAdvanceTimer, [clearAutoAdvanceTimer]);

  const startTimerIfNeeded = useCallback(() => {
    if (roundStartRef.current === null) {
      roundStartRef.current = Date.now();
      setTimerRunning(true);
    }
  }, []);

  const resetTimer = useCallback(() => {
    roundStartRef.current = null;
    setTimerRunning(false);
    setElapsedSec(0);
  }, []);

  // Sync default shuffle from settings until user manually toggles it in this session
  useEffect(() => {
    if (!shuffleTouchedRef.current) {
      setLocateShuffle(effectiveDefaultShuffle);
    }
  }, [effectiveDefaultShuffle]);

  // Local Item Editor state
  const [editorOpen, setEditorOpen] = useState(false);
  const [editorRows, setEditorRows] = useState<Record<string, EditorRowState>>({});
  const [editorBusyId, setEditorBusyId] = useState<string>("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string>("");
  const [editorMsg, setEditorMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const itemsById = useMemo(() => {
    const map = new Map<string, QuizItemRecord>();
    for (const item of items) map.set(item.id, item);
    return map;
  }, [items]);

  const regionLookup = useMemo(() => {
    const exact = new Map<string, QuizItemRecord[]>();
    const lower = new Map<string, { canonicalId: string; items: QuizItemRecord[] }>();
    for (const item of items) {
      for (const rid of getItemRegionIds(item)) {
        const list = exact.get(rid) || [];
        list.push(item);
        exact.set(rid, list);
        const key = rid.toLowerCase();
        const existing = lower.get(key);
        if (existing) {
          existing.items.push(item);
        } else {
          lower.set(key, { canonicalId: rid, items: [item] });
        }
      }
    }
    return { exact, lower };
  }, [items]);

  const mapAssetRef = useMemo(() => {
    for (const item of items) {
      const ref = item.payload?.map_asset_ref;
      if (typeof ref === "string" && ref.trim()) {
        return ref.trim();
      }
    }
    return "assets/map.svg";
  }, [items]);

  // Reset locateOrder when items or shuffle changes
  useEffect(() => {
    clearAutoAdvanceTimer();
    setLocateOrder(locateShuffle ? shuffleItems(items) : items);
    setLocateIndex(0);
    setLocateResult(null);
    setLocateClickedRegion("");
    setLocateCorrectIds(new Set());
    setLocateWrongIds(new Set());
    setLocateFinished(false);
    attemptRecordedRef.current = false;
  }, [items, locateShuffle, clearAutoAdvanceTimer]);

  // Reset quiz progress when switching deck
  useEffect(() => {
    clearAutoAdvanceTimer();
    shuffleTouchedRef.current = false;
    setMatchedIds(new Set());
    setMissedIds(new Set());
    setGaveUp(false);
    setSelectedItemId("");
    setTypeInput("");
    setTypeFeedback(null);
    setLocateResult(null);
    setLocateClickedRegion("");
    setLocateCorrectIds(new Set());
    setLocateWrongIds(new Set());
    setLocateFinished(false);
    setZoom(1);
    setPan({ x: 0, y: 0 });
    resetTimer();
    attemptRecordedRef.current = false;
  }, [deck.id, clearAutoAdvanceTimer, resetTimer]);

  // Sync editor rows when items update
  useEffect(() => {
    const next: Record<string, EditorRowState> = {};
    for (const item of items) {
      next[item.id] = toEditorRow(item);
    }
    setEditorRows(next);
  }, [items]);

  // Fetch & sanitize SVG
  useEffect(() => {
    let cancelled = false;
    const container = svgContainerRef.current;
    const load = async () => {
      const cleaned = cleanAssetRelPath(mapAssetRef);
      if (!cleaned) {
        setSvgError(tr("quiz.map.invalidAssetRef", "Invalid map asset path."));
        return;
      }
      setSvgLoading(true);
      setSvgError("");
      try {
        const base = await hostBridge.getBackendUrl();
        const normalized = cleaned.startsWith("assets/")
          ? cleaned.slice("assets/".length)
          : cleaned;
        let res = await fetch(
          `${base}/api/modules/quiz/decks/${encodeURIComponent(deck.id)}/assets/${encodeAssetRelPath(normalized)}`
        );
        if (res.status === 404 && normalized !== cleaned) {
          res = await fetch(
            `${base}/api/modules/quiz/decks/${encodeURIComponent(deck.id)}/assets/${encodeAssetRelPath(cleaned)}`
          );
        }
        if (!res.ok) {
          throw new Error(`HTTP ${res.status} (${cleaned})`);
        }
        const rawText = await res.text();
        const svgEl = sanitizeSvgString(rawText);
        if (cancelled) return;
        svgElRef.current = svgEl;
        if (container) {
          container.innerHTML = "";
          container.appendChild(svgEl);
        }
        setSvgVersion((v) => v + 1);
      } catch (err: unknown) {
        if (!cancelled) {
          svgElRef.current = null;
          if (container) container.innerHTML = "";
          setSvgError(err instanceof Error ? err.message : String(err));
        }
      } finally {
        if (!cancelled) setSvgLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [deck.id, mapAssetRef, tr]);

  const currentLocateItem = locateOrder[locateIndex] || null;
  const typeRoundComplete =
    items.length > 0 && (gaveUp || matchedIds.size >= items.length);

  // Elapsed timer for active Quiz session (lazy: only ticks after first submitted answer)
  useEffect(() => {
    if (mode !== "quiz" || !timerRunning) return;
    if (subMode === "type_to_fill" && typeRoundComplete) return;
    if (subMode === "click_to_locate" && locateFinished) return;
    const timer = window.setInterval(() => {
      if (roundStartRef.current !== null) {
        setElapsedSec(Math.floor((Date.now() - roundStartRef.current) / 1000));
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [mode, subMode, timerRunning, typeRoundComplete, locateFinished]);

  // Notify parent about anti-spoiler lock state
  useEffect(() => {
    if (!onUnlockCard) return;
    if (mode === "anki") {
      onUnlockCard(Boolean(currentDueEntry && ankiRevealed));
      return;
    }
    if (subMode === "type_to_fill") {
      const selectedRevealed =
        Boolean(selectedItemId) &&
        (matchedIds.has(selectedItemId) || missedIds.has(selectedItemId) || gaveUp);
      onUnlockCard(typeRoundComplete || selectedRevealed);
      return;
    }
    onUnlockCard(locateFinished || locateResult !== null);
  }, [
    mode,
    subMode,
    currentDueEntry,
    ankiRevealed,
    selectedItemId,
    matchedIds,
    missedIds,
    gaveUp,
    typeRoundComplete,
    locateFinished,
    locateResult,
    onUnlockCard,
  ]);

  // Apply SVG visual states & inject micro-region hit overlays whenever game state or SVG updates
  useEffect(() => {
    const svgEl = svgElRef.current;
    if (!svgEl) return;

    svgEl.setAttribute("data-heron-view", mode);
    svgEl.setAttribute("data-heron-mode", subMode);

    const findElementsForRegionId = (regionId: string): Element[] => {
      const found: Element[] = [];
      try {
        const direct = svgEl.querySelectorAll(`#${CSS.escape(regionId)}`);
        direct.forEach((el) => found.push(el));
      } catch {
        // Fallback below
      }
      if (found.length > 0) return found;
      const lowerId = regionId.toLowerCase();
      svgEl.querySelectorAll("[id]").forEach((el) => {
        if (el.id.toLowerCase() === lowerId) found.push(el);
      });
      return found;
    };

    const regionStates = new Map<string, RegionVisualState>();
    const setRegionState = (rid: string, state: RegionVisualState) => {
      const key = rid.toLowerCase();
      // Preserve higher-priority states when multiple items share a region
      const prev = regionStates.get(key);
      const priority: Record<RegionVisualState, number> = {
        default: 0,
        missed: 1,
        matched: 2,
        target: 3,
        wrong: 4,
      };
      if (!prev || priority[state] >= priority[prev]) {
        regionStates.set(key, state);
      }
    };

    if (mode === "anki") {
      if (currentDueEntry) {
        for (const rid of getItemRegionIds(currentDueEntry.item)) {
          setRegionState(rid, "target");
        }
      }
    } else if (subMode === "type_to_fill") {
      for (const item of items) {
        const rids = getItemRegionIds(item);
        if (matchedIds.has(item.id)) {
          rids.forEach((r) => setRegionState(r, "matched"));
        } else if (missedIds.has(item.id)) {
          rids.forEach((r) => setRegionState(r, "missed"));
        }
      }
      if (selectedItemId) {
        const sel = itemsById.get(selectedItemId);
        if (sel && (matchedIds.has(sel.id) || missedIds.has(sel.id) || gaveUp)) {
          getItemRegionIds(sel).forEach((r) => setRegionState(r, "target"));
        }
      }
    } else {
      for (const item of items) {
        const rids = getItemRegionIds(item);
        if (locateCorrectIds.has(item.id)) {
          rids.forEach((r) => setRegionState(r, "matched"));
        } else if (locateWrongIds.has(item.id)) {
          rids.forEach((r) => setRegionState(r, "missed"));
        }
      }
      if (locateResult && currentLocateItem) {
        if (locateResult.correct) {
          getItemRegionIds(currentLocateItem).forEach((r) => setRegionState(r, "matched"));
        } else {
          if (locateClickedRegion) {
            setRegionState(locateClickedRegion, "wrong");
          }
          getItemRegionIds(currentLocateItem).forEach((r) => setRegionState(r, "target"));
        }
      }
    }

    // Reset all previously marked nodes first
    svgEl.querySelectorAll("[data-heron-region='1']").forEach((el) => {
      el.setAttribute("data-heron-state", "default");
      el.removeAttribute("data-heron-clickable");
    });

    const isClickableRegion = (rid: string): boolean => {
      if (mode === "anki") return false;
      if (subMode === "click_to_locate") return !locateFinished && locateResult === null;
      const matchedList = regionLookup.lower.get(rid.toLowerCase())?.items || [];
      return matchedList.some((it) => matchedIds.has(it.id) || missedIds.has(it.id) || gaveUp);
    };

    const allKnownIds = new Set<string>(regionLookup.exact.keys());
    if (locateClickedRegion) allKnownIds.add(locateClickedRegion);
    if (currentDueEntry) {
      for (const rid of getItemRegionIds(currentDueEntry.item)) allKnownIds.add(rid);
    }

    for (const rid of allKnownIds) {
      const state = regionStates.get(rid.toLowerCase()) || "default";
      const clickable = isClickableRegion(rid);
      for (const el of findElementsForRegionId(rid)) {
        applyStateToElement(el, state, clickable);
      }
    }

    // In click_to_locate, make any shape inside SVG with an id clickable if not yet answered
    if (mode === "quiz" && subMode === "click_to_locate" && !locateFinished && !locateResult) {
      svgEl.querySelectorAll("[id]").forEach((el) => {
        if (el.tagName.toLowerCase() === "svg") return;
        const tag = el.tagName.toLowerCase();
        if (tag === "defs" || tag === "style" || tag === "clippath") return;
        if (!el.hasAttribute("data-heron-region")) {
          applyStateToElement(el, "default", true);
        }
      });
    }

    // F4: Auto-inject circular hit overlays for micro-regions (max(w, h) < 16 SVG units)
    const oldOverlays = svgEl.querySelector("g.quiz-map-hit-overlays");
    if (oldOverlays) oldOverlays.remove();

    const overlayGroup = document.createElementNS(SVG_NS, "g");
    overlayGroup.setAttribute("class", "quiz-map-hit-overlays");

    for (const [, entry] of regionLookup.lower.entries()) {
      const rid = entry.canonicalId;
      const els = findElementsForRegionId(rid);
      if (els.length === 0) continue;

      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;

      for (const el of els) {
        if (!(el instanceof SVGGraphicsElement)) continue;
        try {
          const bbox = el.getBBox();
          if (bbox.width <= 0 && bbox.height <= 0) continue;
          if (bbox.x < minX) minX = bbox.x;
          if (bbox.y < minY) minY = bbox.y;
          if (bbox.x + bbox.width > maxX) maxX = bbox.x + bbox.width;
          if (bbox.y + bbox.height > maxY) maxY = bbox.y + bbox.height;
        } catch {
          // Ignore elements without measurable bbox
        }
      }

      if (!Number.isFinite(minX)) continue;
      const width = maxX - minX;
      const height = maxY - minY;
      if (Math.max(width, height) >= MICRO_REGION_THRESHOLD) continue;

      const cx = minX + width / 2;
      const cy = minY + height / 2;
      const state = regionStates.get(rid.toLowerCase()) || "default";
      const clickable = isClickableRegion(rid);

      const circle = document.createElementNS(SVG_NS, "circle");
      circle.setAttribute("cx", String(cx));
      circle.setAttribute("cy", String(cy));
      circle.setAttribute("r", String(MICRO_HIT_RADIUS));
      circle.setAttribute("data-region-id", rid);
      circle.setAttribute("class", "quiz-map-micro-hit");
      circle.setAttribute("data-heron-region", "1");
      circle.setAttribute("data-heron-state", state);
      if (clickable) {
        circle.setAttribute("data-heron-clickable", "1");
      }
      overlayGroup.appendChild(circle);
    }

    if (overlayGroup.childNodes.length > 0) {
      svgEl.appendChild(overlayGroup);
    }
  }, [
    svgVersion,
    mode,
    subMode,
    items,
    itemsById,
    regionLookup,
    matchedIds,
    missedIds,
    gaveUp,
    selectedItemId,
    currentDueEntry,
    locateCorrectIds,
    locateWrongIds,
    locateResult,
    locateClickedRegion,
    currentLocateItem,
    locateFinished,
  ]);

  const recordAttemptOnce = useCallback(
    async (score: number, total: number, detail: Record<string, unknown>) => {
      if (attemptRecordedRef.current) return;
      attemptRecordedRef.current = true;
      setTimerRunning(false);
      const duration =
        roundStartRef.current !== null
          ? Math.max(0.1, Math.round(((Date.now() - roundStartRef.current) / 1000) * 10) / 10)
          : 0.1;
      setElapsedSec(Math.floor(duration));
      try {
        await onRecordAttempt(score, total, duration, detail);
      } catch {
        // Non-blocking: UI keeps summary visible
      }
    },
    [onRecordAttempt]
  );

  // Extract matched item ids from flexible backend match-input response
  const callMatchInput = useCallback(
    async (rawInput: string): Promise<string[]> => {
      const data = await api.matchQuizDeckInput(
        deck.id,
        rawInput,
        Array.from(matchedIds)
      );
      const ids: string[] = [];
      const pushId = (val: unknown) => {
        if (typeof val === "string" && val.trim() && !ids.includes(val.trim())) {
          ids.push(val.trim());
        }
      };
      if (Array.isArray(data.item_ids)) {
        for (const id of data.item_ids) pushId(id);
      }
      if (Array.isArray(data.matched_item_ids)) {
        for (const id of data.matched_item_ids) pushId(id);
      }
      if (Array.isArray(data.matched_items)) {
        for (const entry of data.matched_items) {
          if (entry && typeof entry === "object") {
            const obj = entry as Record<string, unknown>;
            pushId(obj.id ?? obj.item_id);
          } else {
            pushId(entry);
          }
        }
      }
      if (Array.isArray(data.matches)) {
        for (const entry of data.matches) {
          if (entry && typeof entry === "object") {
            const obj = entry as Record<string, unknown>;
            pushId(obj.id ?? obj.item_id);
          }
        }
      }
      if (data.item && typeof data.item === "object") {
        pushId(data.item.id ?? (data.item as { item_id?: string }).item_id);
      }
      pushId(data.item_id);
      return ids;
    },
    [deck.id, matchedIds]
  );

  const findLocalExactMatches = useCallback(
    (rawInput: string): string[] => {
      const norm = normalizeText(rawInput);
      if (!norm) return [];
      const hits: string[] = [];
      for (const item of items) {
        if (matchedIds.has(item.id) || missedIds.has(item.id)) continue;
        if (normalizeText(item.answer_canonical) === norm) {
          hits.push(item.id);
          continue;
        }
        if (item.aliases.some((alias) => normalizeText(alias) === norm)) {
          hits.push(item.id);
        }
      }
      return hits;
    },
    [items, matchedIds, missedIds]
  );

  const commitMatchedIds = useCallback(
    (ids: string[]) => {
      const newlyMatched = ids.filter((id) => itemsById.has(id) && !matchedIds.has(id) && !missedIds.has(id));
      if (newlyMatched.length === 0) return false;
      const nextMatched = new Set(matchedIds);
      for (const id of newlyMatched) nextMatched.add(id);
      setMatchedIds(nextMatched);
      const lastId = newlyMatched[newlyMatched.length - 1];
      setSelectedItemId(lastId);
      const lastItem = itemsById.get(lastId);
      if (lastItem?.card_id) {
        onUnlockCard?.(true);
      }
      setTypeInput("");
      setTypeFeedback({
        kind: "ok",
        text: newlyMatched
          .map((id) => itemsById.get(id)?.answer_canonical || id)
          .join(", "),
      });
      if (nextMatched.size >= items.length && items.length > 0) {
        void recordAttemptOnce(nextMatched.size, items.length, {
          sub_mode: "type_to_fill",
          gave_up: false,
          matched_item_ids: Array.from(nextMatched),
          missed_item_ids: [],
        });
      }
      return true;
    },
    [items.length, itemsById, matchedIds, missedIds, onUnlockCard, recordAttemptOnce]
  );

  const handleTypeSubmit = async (rawValue: string, isAuto: boolean) => {
    const trimmed = rawValue.trim();
    if (!trimmed || typeBusy || typeRoundComplete) return;
    startTimerIfNeeded();
    setTypeBusy(true);
    try {
      let matched: string[] = [];
      try {
        matched = await callMatchInput(trimmed);
      } catch {
        matched = findLocalExactMatches(trimmed);
      }
      const newlyAdded = commitMatchedIds(matched);
      if (!newlyAdded && !isAuto) {
        const alreadyFound = matched.some((id) => matchedIds.has(id));
        setTypeFeedback({
          kind: alreadyFound ? "warn" : "error",
          text: alreadyFound
            ? tr("quiz.map.alreadyMatched", "Already found!")
            : tr("quiz.map.noMatch", "No matching region found."),
        });
      }
    } finally {
      setTypeBusy(false);
      typeInputRef.current?.focus();
    }
  };

  const handleTypeInputChange = (val: string) => {
    setTypeInput(val);
    if (typeFeedback && typeFeedback.kind !== "ok") {
      setTypeFeedback(null);
    }
    if (typeBusy || typeRoundComplete || !val.trim()) return;
    const localHits = findLocalExactMatches(val);
    if (localHits.length > 0) {
      void handleTypeSubmit(val, true);
    }
  };

  const handleGiveUp = () => {
    if (typeRoundComplete) return;
    const nextMissed = new Set<string>();
    for (const item of items) {
      if (!matchedIds.has(item.id)) nextMissed.add(item.id);
    }
    setMissedIds(nextMissed);
    setGaveUp(true);
    setTypeFeedback({
      kind: "warn",
      text: tr("quiz.map.revealedRemaining", "Remaining regions revealed in amber. Click any region to inspect."),
    });
    onUnlockCard?.(true);
    void recordAttemptOnce(matchedIds.size, items.length, {
      sub_mode: "type_to_fill",
      gave_up: true,
      matched_item_ids: Array.from(matchedIds),
      missed_item_ids: Array.from(nextMissed),
    });
  };

  const handleRestartTypeMode = () => {
    clearAutoAdvanceTimer();
    setMatchedIds(new Set());
    setMissedIds(new Set());
    setGaveUp(false);
    setSelectedItemId("");
    setTypeInput("");
    setTypeFeedback(null);
    resetTimer();
    attemptRecordedRef.current = false;
    onUnlockCard?.(false);
    typeInputRef.current?.focus();
  };

  const handleRestartLocateMode = (nextShuffle = locateShuffle) => {
    clearAutoAdvanceTimer();
    shuffleTouchedRef.current = true;
    setLocateShuffle(nextShuffle);
    setLocateOrder(nextShuffle ? shuffleItems(items) : items);
    setLocateIndex(0);
    setLocateResult(null);
    setLocateClickedRegion("");
    setLocateCorrectIds(new Set());
    setLocateWrongIds(new Set());
    setLocateFinished(false);
    resetTimer();
    attemptRecordedRef.current = false;
    onUnlockCard?.(false);
  };

  const advanceLocateItem = useCallback(
    (correctSnapshot: Set<string>, wrongSnapshot: Set<string>) => {
      clearAutoAdvanceTimer();
      if (locateIndex + 1 < locateOrder.length) {
        setLocateIndex((i) => i + 1);
        setLocateResult(null);
        setLocateClickedRegion("");
        onUnlockCard?.(false);
        return;
      }
      setLocateFinished(true);
      onUnlockCard?.(true);
      void recordAttemptOnce(correctSnapshot.size, locateOrder.length, {
        sub_mode: "click_to_locate",
        correct_item_ids: Array.from(correctSnapshot),
        wrong_item_ids: Array.from(wrongSnapshot),
      });
    },
    [clearAutoAdvanceTimer, locateIndex, locateOrder.length, onUnlockCard, recordAttemptOnce]
  );

  const handleNextLocateItem = () => {
    advanceLocateItem(locateCorrectIds, locateWrongIds);
  };

  // Resolve clicked SVG element id (prioritizing data-region-id on micro-hit overlays)
  const resolveClickedRegionId = (target: EventTarget | null): string => {
    const svgEl = svgElRef.current;
    if (!(target instanceof Element) || !svgEl) return "";
    let node: Element | null = target;
    let firstId = "";
    while (node && node !== svgEl) {
      const dataRid = node.getAttribute("data-region-id");
      if (dataRid && dataRid.trim()) {
        const key = dataRid.trim().toLowerCase();
        return regionLookup.lower.get(key)?.canonicalId || dataRid.trim();
      }
      if (node.id) {
        if (!firstId) firstId = node.id;
        if (regionLookup.lower.has(node.id.toLowerCase())) {
          return regionLookup.lower.get(node.id.toLowerCase())!.canonicalId;
        }
      }
      node = node.parentElement;
    }
    return firstId;
  };

  const handleSvgClick = async (e: React.MouseEvent<HTMLDivElement>) => {
    if (dragRef.current.moved) {
      dragRef.current.moved = false;
      return;
    }
    const clickedId = resolveClickedRegionId(e.target);
    if (!clickedId) return;

    if (mode === "anki") return;

    if (subMode === "type_to_fill") {
      const matchedItems = regionLookup.lower.get(clickedId.toLowerCase())?.items || [];
      const revealedItem = matchedItems.find(
        (it) => matchedIds.has(it.id) || missedIds.has(it.id) || gaveUp
      );
      if (revealedItem) {
        setSelectedItemId(revealedItem.id);
        onUnlockCard?.(true);
      }
      return;
    }

    // click_to_locate
    if (locateFinished || locateResult || locateBusy || !currentLocateItem) return;
    startTimerIfNeeded();
    setLocateBusy(true);
    setLocateClickedRegion(clickedId);
    try {
      const res = await api.checkQuizAnswer(
        deck.id,
        currentLocateItem.id,
        `region:${clickedId}`
      );
      setLocateResult(res);
      if (res.correct) {
        const nextCorrect = new Set(locateCorrectIds);
        nextCorrect.add(currentLocateItem.id);
        setLocateCorrectIds(nextCorrect);
        if (effectiveAutoAdvance) {
          clearAutoAdvanceTimer();
          const wrongSnap = new Set(locateWrongIds);
          autoAdvanceTimerRef.current = window.setTimeout(() => {
            autoAdvanceTimerRef.current = null;
            advanceLocateItem(nextCorrect, wrongSnap);
          }, AUTO_ADVANCE_DELAY_MS);
        }
      } else {
        setLocateWrongIds((prev) => new Set(prev).add(currentLocateItem.id));
      }
      onUnlockCard?.(true);
    } catch (err: unknown) {
      setTypeFeedback({
        kind: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setLocateBusy(false);
    }
  };

  // Drag-to-pan handlers
  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    dragRef.current = {
      active: true,
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
      originX: pan.x,
      originY: pan.y,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    if (Math.abs(dx) > DRAG_THRESHOLD_PX || Math.abs(dy) > DRAG_THRESHOLD_PX) {
      dragRef.current.moved = true;
      setPan({ x: dragRef.current.originX + dx, y: dragRef.current.originY + dy });
    }
  };

  const handlePointerUp = () => {
    dragRef.current.active = false;
  };

  // Native non-passive wheel listener to prevent zooming from scrolling the outer page
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      e.stopPropagation();
      const delta = e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP;
      setZoom((z) =>
        Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Math.round((z + delta) * 100) / 100))
      );
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      el.removeEventListener("wheel", onWheel);
    };
  }, []);

  // Local Item Editor handlers
  const handleSaveEditorRow = async (item: QuizItemRecord) => {
    const row = editorRows[item.id];
    if (!row) return;
    setEditorBusyId(item.id);
    setEditorMsg(null);
    try {
      const nextAliases = row.aliasesText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const nextRegionId = row.region_id.trim();
      const nextPayload: Record<string, unknown> = { ...(item.payload || {}) };
      if (nextRegionId) {
        nextPayload.region_id = nextRegionId;
        const existingArr = Array.isArray(nextPayload.region_ids)
          ? (nextPayload.region_ids as unknown[]).filter((x): x is string => typeof x === "string")
          : [];
        nextPayload.region_ids =
          existingArr.length > 1
            ? [nextRegionId, ...existingArr.slice(1).filter((r) => r !== nextRegionId)]
            : [nextRegionId];
      } else {
        delete nextPayload.region_id;
        delete nextPayload.region_ids;
      }
      await api.updateQuizDeckItem(deck.id, item.id, {
        prompt: row.prompt.trim(),
        answer_canonical: row.answer_canonical.trim(),
        aliases: nextAliases,
        payload: nextPayload,
      });
      setEditorMsg({
        kind: "ok",
        text: tr("quiz.map.itemSaved", `Saved "${row.answer_canonical.trim()}".`),
      });
      onItemsChanged();
    } catch (err: unknown) {
      setEditorMsg({
        kind: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setEditorBusyId("");
    }
  };

  const handleDeleteEditorItem = async (itemId: string) => {
    setEditorBusyId(itemId);
    setEditorMsg(null);
    try {
      await api.deleteQuizDeckItem(deck.id, itemId);
      setConfirmDeleteId("");
      setEditorMsg({
        kind: "ok",
        text: tr("quiz.map.itemDeleted", "Item deleted."),
      });
      onItemsChanged();
    } catch (err: unknown) {
      setEditorMsg({
        kind: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setEditorBusyId("");
    }
  };

  const selectedItem = selectedItemId ? itemsById.get(selectedItemId) || null : null;
  const selectedIsRevealed =
    Boolean(selectedItem) &&
    (matchedIds.has(selectedItem!.id) || missedIds.has(selectedItem!.id) || gaveUp);

  // N2: Deterministic sorted sections for JetPunk-style multi-column aligned answer grid
  const orderedSections = useMemo(() => {
    const sorted = [...items].sort((a, b) => {
      const sDiff = (a.section_order ?? 0) - (b.section_order ?? 0);
      if (sDiff !== 0) return sDiff;
      return (a.item_order ?? 0) - (b.item_order ?? 0);
    });
    const groups: Array<{ title: string; entries: Array<{ item: QuizItemRecord; slotNo: number }> }> = [];
    const indexByTitle = new Map<string, number>();
    sorted.forEach((item, idx) => {
      const key = (item.section_title || "").trim();
      let gi = indexByTitle.get(key);
      if (gi === undefined) {
        gi = groups.length;
        indexByTitle.set(key, gi);
        groups.push({ title: key, entries: [] });
      }
      groups[gi].entries.push({ item, slotNo: idx + 1 });
    });
    return groups;
  }, [items]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <style>{SCOPED_MAP_CSS}</style>

      {/* Top Toolbar (F2: explicit surface & text colors) */}
      <div className="quiz-map-toolbar">
        {mode === "quiz" ? (
          <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <div className="quiz-segmented-bar">
              <button
                type="button"
                className={subMode === "type_to_fill" ? "active" : ""}
                onClick={() => {
                  clearAutoAdvanceTimer();
                  resetTimer();
                  setSubMode("type_to_fill");
                  setTypeFeedback(null);
                }}
              >
                {tr("quiz.map.modeTypeToFill", "Type to Fill")}
              </button>
              <button
                type="button"
                className={subMode === "click_to_locate" ? "active" : ""}
                onClick={() => {
                  clearAutoAdvanceTimer();
                  resetTimer();
                  setSubMode("click_to_locate");
                  setTypeFeedback(null);
                }}
              >
                {tr("quiz.map.modeClickToLocate", "Click to Locate")}
              </button>
            </div>
            <span className="badge">
              {subMode === "type_to_fill"
                ? `${matchedIds.size} / ${items.length}`
                : `${locateCorrectIds.size} / ${locateOrder.length}`}
            </span>
            <span
              className="muted"
              style={{ fontSize: 12.5, fontVariantNumeric: "tabular-nums", fontWeight: 600 }}
            >
              {formatDuration(elapsedSec)}
            </span>
          </div>
        ) : (
          <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span className="badge">{tr("quiz.map.ankiRegionRecall", "Region Recall")}</span>
            {currentDueEntry && (
              <span className="muted" style={{ fontSize: 12.5 }}>
                {currentDueEntry.item.section_title || deck.title} ·{" "}
                {currentDueEntry.review_card.state} · reps {currentDueEntry.review_card.reps}
              </span>
            )}
          </div>
        )}

        <div className="quiz-map-zoom-bar">
          <button
            type="button"
            className="quiz-compact-btn"
            style={{ boxShadow: "none", transform: "none" }}
            onClick={() =>
              setZoom((z) => Math.max(MIN_ZOOM, Math.round((z - ZOOM_STEP) * 100) / 100))
            }
            title={tr("quiz.map.zoomOut", "Zoom Out")}
          >
            −
          </button>
          <span
            style={{
              fontSize: 12,
              minWidth: 44,
              textAlign: "center",
              fontVariantNumeric: "tabular-nums",
              color: "var(--text-primary)",
            }}
          >
            {Math.round(zoom * 100)}%
          </span>
          <button
            type="button"
            className="quiz-compact-btn"
            style={{ boxShadow: "none", transform: "none" }}
            onClick={() =>
              setZoom((z) => Math.min(MAX_ZOOM, Math.round((z + ZOOM_STEP) * 100) / 100))
            }
            title={tr("quiz.map.zoomIn", "Zoom In")}
          >
            +
          </button>
          <button
            type="button"
            className="quiz-compact-btn"
            style={{ boxShadow: "none", transform: "none" }}
            onClick={() => {
              setZoom(1);
              setPan({ x: 0, y: 0 });
            }}
          >
            {tr("quiz.map.resetView", "Reset")}
          </button>
          <button
            type="button"
            className={`quiz-compact-btn ${editorOpen ? "primary" : ""}`}
            style={{ boxShadow: "none", transform: "none" }}
            onClick={() => setEditorOpen((v) => !v)}
          >
            {editorOpen
              ? tr("quiz.map.closeEditor", "Hide Items")
              : tr("quiz.map.editItems", "Edit Items")}
          </button>
        </div>
      </div>

      {/* Mode-specific Controls Above Map */}
      {mode === "quiz" && subMode === "type_to_fill" && (
        <div className="panel" style={{ padding: 10, display: "flex", flexDirection: "column", gap: 8 }}>
          <form
            className="row"
            style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}
            onSubmit={(e) => {
              e.preventDefault();
              void handleTypeSubmit(typeInput, false);
            }}
          >
            <input
              ref={typeInputRef}
              type="text"
              value={typeInput}
              disabled={typeRoundComplete || items.length === 0}
              placeholder={tr(
                "quiz.map.typePlaceholder",
                "Type a country or region name..."
              )}
              onChange={(e) => handleTypeInputChange(e.target.value)}
              style={{ flex: "1 1 240px", height: 36, boxSizing: "border-box", margin: 0 }}
            />
            {!typeRoundComplete ? (
              <>
                <button
                  type="submit"
                  className="primary"
                  disabled={typeBusy || !typeInput.trim()}
                  style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
                >
                  {tr("quiz.map.submitBtn", "Submit")}
                </button>
                <button
                  type="button"
                  className="danger quiz-compact-btn"
                  disabled={items.length === 0}
                  onClick={handleGiveUp}
                  style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
                >
                  {tr("quiz.map.giveUpBtn", "Give Up / Reveal Remaining")}
                </button>
              </>
            ) : (
              <button
                type="button"
                className="primary"
                onClick={handleRestartTypeMode}
                style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
              >
                {tr("quiz.player.restartRound", "Restart")}
              </button>
            )}
          </form>

          {typeFeedback && (
            <div
              className={
                typeFeedback.kind === "warn"
                  ? "quiz-warning-inline"
                  : `status-inline ${
                      typeFeedback.kind === "ok"
                        ? "status-inline--success"
                        : "status-inline--error"
                    }`
              }
              style={{ padding: "6px 10px", fontSize: 12.5, margin: 0 }}
            >
              {typeFeedback.text}
            </div>
          )}

          {typeRoundComplete && (
            <div className="muted" style={{ fontSize: 13 }}>
              {tr("quiz.player.scoreLabel", "Score")}:{" "}
              <strong>
                {matchedIds.size} / {items.length}
              </strong>{" "}
              ({items.length > 0 ? Math.round((matchedIds.size / items.length) * 100) : 0}%) ·{" "}
              {formatDuration(elapsedSec)} ·{" "}
              {tr("quiz.map.clickToInspectHint", "Click any region on the map to view its card or add to Anki.")}
            </div>
          )}
        </div>
      )}

      {mode === "quiz" && subMode === "click_to_locate" && (
        <div className="panel" style={{ padding: 10, display: "flex", flexDirection: "column", gap: 8 }}>
          {locateFinished ? (
            <div
              className="row"
              style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}
            >
              <div>
                <strong>{tr("quiz.player.roundSummary", "Round Summary")}</strong>
                <div className="muted" style={{ fontSize: 13, marginTop: 2 }}>
                  {tr("quiz.player.scoreLabel", "Score")}:{" "}
                  <strong>
                    {locateCorrectIds.size} / {locateOrder.length}
                  </strong>{" "}
                  (
                  {locateOrder.length > 0
                    ? Math.round((locateCorrectIds.size / locateOrder.length) * 100)
                    : 0}
                  %) · {formatDuration(elapsedSec)}
                </div>
              </div>
              <button
                type="button"
                className="primary"
                style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
                onClick={() => handleRestartLocateMode(locateShuffle)}
              >
                {tr("quiz.player.restartRound", "Restart")}
              </button>
            </div>
          ) : currentLocateItem ? (
            <>
              <div
                className="row"
                style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}
              >
                <div>
                  <div className="muted" style={{ fontSize: 12 }}>
                    {tr("quiz.map.locatePromptLabel", "Click on the map to locate")} ({locateIndex + 1} /{" "}
                    {locateOrder.length})
                  </div>
                  <div style={{ fontSize: 20, fontWeight: 700, marginTop: 2 }}>
                    {currentLocateItem.answer_canonical || currentLocateItem.prompt}
                  </div>
                  {currentLocateItem.prompt &&
                    normalizeText(currentLocateItem.prompt) !==
                      normalizeText(currentLocateItem.answer_canonical) && (
                      <div className="muted" style={{ fontSize: 12.5 }}>
                        {currentLocateItem.prompt}
                      </div>
                    )}
                </div>
                <div className="row" style={{ gap: 6, alignItems: "center" }}>
                  <button
                    type="button"
                    className="quiz-compact-btn"
                    style={{ boxShadow: "none", transform: "none" }}
                    onClick={() => handleRestartLocateMode(!locateShuffle)}
                  >
                    {locateShuffle
                      ? tr("quiz.player.orderShuffle", "Shuffle")
                      : tr("quiz.player.orderSequential", "Sequential")}
                  </button>
                  {locateResult && (
                    <button
                      type="button"
                      className="primary"
                      style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
                      onClick={handleNextLocateItem}
                    >
                      {locateIndex + 1 >= locateOrder.length
                        ? tr("quiz.player.finishRound", "Finish")
                        : tr("quiz.player.nextItem", "Next")}
                    </button>
                  )}
                </div>
              </div>

              {locateResult && (
                <div
                  className={`quiz-answer-feedback ${
                    locateResult.correct
                      ? "quiz-answer-feedback--ok"
                      : "quiz-answer-feedback--wrong"
                  }`}
                >
                  <div
                    className="row"
                    style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}
                  >
                    <span>
                      <strong>
                        {locateResult.correct
                          ? tr("quiz.player.correctExact", "Correct!")
                          : tr("quiz.player.incorrect", "Incorrect")}
                      </strong>
                      {!locateResult.correct && locateClickedRegion && (
                        <span className="muted" style={{ marginLeft: 8, fontSize: 12.5 }}>
                          ({tr("quiz.map.clickedRegion", "Clicked")}:{" "}
                          {regionLookup.lower.get(locateClickedRegion.toLowerCase())?.items[0]
                            ?.answer_canonical || locateClickedRegion}
                          )
                        </span>
                      )}
                    </span>
                    <div className="row" style={{ gap: 6 }}>
                      {currentLocateItem.card_id && (
                        <button
                          type="button"
                          className="quiz-compact-btn"
                          style={{ boxShadow: "none", transform: "none" }}
                          onClick={() => onOpenCard(currentLocateItem.card_id)}
                        >
                          {tr("quiz.card.viewCard", "View Country Card")}
                        </button>
                      )}
                      <button
                        type="button"
                        className="quiz-compact-btn"
                        disabled={enrolledItemIds.has(currentLocateItem.id)}
                        style={{ boxShadow: "none", transform: "none" }}
                        onClick={() => onEnrollItem(currentLocateItem.id)}
                      >
                        {enrolledItemIds.has(currentLocateItem.id)
                          ? tr("quiz.anki.inQueue", "In Anki")
                          : tr("quiz.anki.addOne", "Add to Anki")}
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="muted">{tr("quiz.player.noItems", "No items in this deck.")}</div>
          )}
        </div>
      )}

      {/* SVG Map Viewport */}
      <div
        ref={viewportRef}
        className="panel quiz-map-viewport"
        style={{
          cursor: zoom > 1 ? "grab" : "default",
        }}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
      >
        {svgLoading && (
          <div
            className="muted"
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              zIndex: 2,
            }}
          >
            {tr("common.loading", "Loading map...")}
          </div>
        )}
        {svgError && (
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              padding: 16,
              zIndex: 2,
            }}
          >
            <div className="status-inline status-inline--error">
              {tr("quiz.map.loadFailed", "Failed to load SVG map")}: {svgError}
            </div>
          </div>
        )}
        <div
          ref={svgContainerRef}
          className="heron-svg-map-canvas"
          onClick={(e) => void handleSvgClick(e)}
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
          }}
        />
      </div>

      {/* Selected Revealed Region Inspector (type_to_fill) */}
      {mode === "quiz" && subMode === "type_to_fill" && selectedItem && selectedIsRevealed && (
        <div className="panel" style={{ padding: 10 }}>
          <div
            className="row"
            style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}
          >
            <div>
              <div className="row" style={{ gap: 8, alignItems: "center" }}>
                <strong style={{ fontSize: 16 }}>{selectedItem.answer_canonical}</strong>
                <span className="badge">
                  {matchedIds.has(selectedItem.id)
                    ? tr("quiz.map.stateMatched", "Found")
                    : tr("quiz.map.stateMissed", "Missed")}
                </span>
              </div>
              {selectedItem.aliases.length > 0 && (
                <div className="muted" style={{ fontSize: 12.5, marginTop: 2 }}>
                  {tr("quiz.player.aliasesLabel", "Aliases")}: {selectedItem.aliases.join(", ")}
                </div>
              )}
              {typeof selectedItem.payload?.explanation === "string" &&
                selectedItem.payload.explanation && (
                  <div style={{ fontSize: 12.5, marginTop: 4 }}>
                    {selectedItem.payload.explanation}
                  </div>
                )}
            </div>
            <div className="row" style={{ gap: 6 }}>
              {selectedItem.card_id && (
                <button
                  type="button"
                  className="quiz-compact-btn"
                  style={{ boxShadow: "none", transform: "none" }}
                  onClick={() => onOpenCard(selectedItem.card_id)}
                >
                  {tr("quiz.card.viewCard", "View Country Card")}
                </button>
              )}
              <button
                type="button"
                className="quiz-compact-btn"
                disabled={enrolledItemIds.has(selectedItem.id)}
                style={{ boxShadow: "none", transform: "none" }}
                onClick={() => onEnrollItem(selectedItem.id)}
              >
                {enrolledItemIds.has(selectedItem.id)
                  ? tr("quiz.anki.inQueue", "In Anki")
                  : tr("quiz.anki.addOne", "Add to Anki")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* N2: JetPunk-style multi-column aligned answer grid (type_to_fill) */}
      {mode === "quiz" && subMode === "type_to_fill" && items.length > 0 && (
        <div className="quiz-map-answer-table-wrap">
          <div
            className="row"
            style={{ justifyContent: "space-between", alignItems: "center", gap: 8, fontSize: 12.5 }}
          >
            <strong>
              {tr("quiz.map.answerTableTitle", "Answer Table")} ({matchedIds.size} /{" "}
              {items.length})
            </strong>
            {missedIds.size > 0 && (
              <span style={{ color: "var(--color-danger-text)", fontWeight: 600 }}>
                {tr("quiz.map.missedList", "Missed")}: {missedIds.size}
              </span>
            )}
          </div>

          {orderedSections.map((group, gi) => (
            <div key={group.title || `sec-${gi}`}>
              {group.title && orderedSections.length > 1 && (
                <div className="quiz-map-answer-section-title">{group.title}</div>
              )}
              <div className="quiz-map-answer-grid">
                {group.entries.map(({ item, slotNo }) => {
                  const isFound = matchedIds.has(item.id);
                  const isMissed = missedIds.has(item.id);
                  const isRevealed = isFound || isMissed;
                  const cellClass = `quiz-map-answer-cell${
                    isFound ? " quiz-map-answer-cell--found" : ""
                  }${isMissed ? " quiz-map-answer-cell--missed" : ""}${
                    selectedItemId === item.id ? " is-selected" : ""
                  }`;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={cellClass}
                      disabled={!isRevealed}
                      title={isRevealed ? item.answer_canonical : undefined}
                      onClick={() => {
                        if (!isRevealed) return;
                        setSelectedItemId(item.id);
                        onUnlockCard?.(true);
                        if (item.card_id) onOpenCard(item.card_id);
                      }}
                    >
                      <span className="quiz-map-answer-idx">{slotNo}.</span>
                      {isRevealed ? (
                        <span className="quiz-map-answer-text">
                          {item.answer_canonical}
                        </span>
                      ) : (
                        <span className="quiz-map-answer-blank" />
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Anki Mode Answer & Rating Panel */}
      {mode === "anki" && currentDueEntry && (
        <div className="quiz-question-card" style={{ padding: 14 }}>
          <div
            className="row"
            style={{ justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8 }}
          >
            <div style={{ fontWeight: 600 }}>
              {tr("quiz.map.identifyRegion", "Identify the highlighted region on the map.")}
            </div>
            {onRetireAnki && (
              <button
                type="button"
                className="quiz-compact-btn"
                disabled={ankiBusy}
                style={{ boxShadow: "none", transform: "none" }}
                onClick={() => onRetireAnki()}
              >
                {tr("quiz.anki.retireBtn", "Retire")}
              </button>
            )}
          </div>

          {!ankiRevealed ? (
            <div style={{ marginTop: 8 }}>
              <button
                type="button"
                className="primary"
                disabled={ankiBusy}
                onClick={() => onRevealAnki?.()}
                style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
              >
                {tr("quiz.anki.revealBtn", "Reveal Answer")} (Space)
              </button>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 8 }}>
              <div className="quiz-anki-answer-box">
                <div style={{ fontSize: 20, fontWeight: 700 }}>
                  {currentDueEntry.item.answer_canonical}
                </div>
                {currentDueEntry.item.aliases.length > 0 && (
                  <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                    {tr("quiz.player.aliasesLabel", "Aliases")}:{" "}
                    {currentDueEntry.item.aliases.join(", ")}
                  </div>
                )}
                {typeof currentDueEntry.item.payload?.explanation === "string" &&
                  currentDueEntry.item.payload.explanation && (
                    <div style={{ fontSize: 13, marginTop: 6 }}>
                      {currentDueEntry.item.payload.explanation}
                    </div>
                  )}
              </div>

              {currentDueEntry.item.card_id && (
                <div>
                  <button
                    type="button"
                    className="quiz-compact-btn"
                    style={{ boxShadow: "none", transform: "none" }}
                    onClick={() => onOpenCard(currentDueEntry.item.card_id)}
                  >
                    {tr("quiz.card.viewCard", "View Country Card")}
                  </button>
                </div>
              )}

              <div className="quiz-fsrs-rating-bar">
                {RATING_OPTIONS.map(({ key, rating, shortcut }) => {
                  const preview =
                    currentDueEntry.rating_previews[key] ||
                    currentDueEntry.rating_previews[String(rating)];
                  return (
                    <button
                      key={key}
                      type="button"
                      disabled={ankiBusy}
                      className={`quiz-fsrs-btn quiz-fsrs-btn--${key}`}
                      onClick={() => onRateAnki?.(rating)}
                    >
                      <span style={{ fontWeight: 600 }}>
                        {tr(`quiz.anki.rate.${key}`, key.toUpperCase())} ({shortcut})
                      </span>
                      <span className="muted" style={{ fontSize: 12 }}>
                        {preview?.interval_label ?? ""}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Local Item Editor Drawer */}
      {editorOpen && (
        <div className="panel" style={{ padding: 12, display: "flex", flexDirection: "column", gap: 10 }}>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <strong style={{ fontSize: 14 }}>
              {tr("quiz.map.editorTitle", "Edit Map Items")} ({items.length})
            </strong>
            <button
              type="button"
              className="quiz-compact-btn"
              style={{ boxShadow: "none", transform: "none" }}
              onClick={() => setEditorOpen(false)}
            >
              {tr("common.close", "Close")}
            </button>
          </div>

          {editorMsg && (
            <div
              className={`status-inline ${
                editorMsg.kind === "ok" ? "status-inline--success" : "status-inline--error"
              }`}
              style={{ fontSize: 12.5, padding: "6px 10px" }}
            >
              {editorMsg.text}
            </div>
          )}

          <div className="quiz-draft-items-scroll" style={{ maxHeight: 280, overflow: "auto" }}>
            <table className="quiz-draft-table">
              <thead>
                <tr>
                  <th style={{ width: 32 }}>#</th>
                  <th>{tr("quiz.draft.colPrompt", "Prompt")}</th>
                  <th>{tr("quiz.draft.colAnswer", "Answer")}</th>
                  <th>{tr("quiz.draft.colAliases", "Aliases")}</th>
                  <th>{tr("quiz.map.colRegionId", "Region ID")}</th>
                  <th style={{ width: 124 }}>{tr("quiz.map.colActions", "Actions")}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item, idx) => {
                  const row = editorRows[item.id] || toEditorRow(item);
                  const busy = editorBusyId === item.id;
                  const confirming = confirmDeleteId === item.id;
                  return (
                    <tr key={item.id}>
                      <td className="muted">{idx + 1}</td>
                      <td>
                        <input
                          type="text"
                          value={row.prompt}
                          disabled={busy}
                          onChange={(e) =>
                            setEditorRows((prev) => ({
                              ...prev,
                              [item.id]: { ...row, prompt: e.target.value },
                            }))
                          }
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          value={row.answer_canonical}
                          disabled={busy}
                          onChange={(e) =>
                            setEditorRows((prev) => ({
                              ...prev,
                              [item.id]: { ...row, answer_canonical: e.target.value },
                            }))
                          }
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          value={row.aliasesText}
                          disabled={busy}
                          onChange={(e) =>
                            setEditorRows((prev) => ({
                              ...prev,
                              [item.id]: { ...row, aliasesText: e.target.value },
                            }))
                          }
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          value={row.region_id}
                          disabled={busy}
                          onChange={(e) =>
                            setEditorRows((prev) => ({
                              ...prev,
                              [item.id]: { ...row, region_id: e.target.value },
                            }))
                          }
                        />
                      </td>
                      <td>
                        <div className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
                          <button
                            type="button"
                            className="quiz-compact-btn"
                            disabled={busy}
                            style={{ boxShadow: "none", transform: "none" }}
                            onClick={() => void handleSaveEditorRow(item)}
                          >
                            {tr("common.save", "Save")}
                          </button>
                          {confirming ? (
                            <button
                              type="button"
                              className="danger quiz-compact-btn"
                              disabled={busy}
                              style={{ boxShadow: "none", transform: "none" }}
                              onClick={() => void handleDeleteEditorItem(item.id)}
                            >
                              {tr("common.confirm", "Confirm")}
                            </button>
                          ) : (
                            <button
                              type="button"
                              className="danger quiz-compact-btn"
                              disabled={busy}
                              style={{ boxShadow: "none", transform: "none" }}
                              onClick={() => setConfirmDeleteId(item.id)}
                            >
                              {tr("common.delete", "Delete")}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
