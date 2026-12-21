/** Shared asset URL resolution and strict SVG sanitization for Memory Quiz. */

const BLOCKED_SVG_TAGS = new Set([
  "script",
  "foreignobject",
  "iframe",
  "object",
  "embed",
  "title",
  "handler",
  "listener",
]);

/**
 * Normalize a relative asset path and reject directory traversal attempts.
 * Returns an unencoded slash-joined relative path, or empty string if invalid.
 */
export function cleanAssetRelPath(rawRef: string): string {
  const parts = rawRef
    .replace(/\\/g, "/")
    .replace(/^\.?\//, "")
    .split("/")
    .filter((seg) => seg && seg !== ".");
  if (parts.length === 0 || parts.includes("..")) return "";
  return parts.join("/");
}

/**
 * Encode each segment of a cleaned relative path for safe URL interpolation.
 */
export function encodeAssetRelPath(cleanedRel: string): string {
  if (!cleanedRel) return "";
  return cleanedRel.split("/").map(encodeURIComponent).join("/");
}

/**
 * Resolve a quiz `asset_ref` into a fetchable URL according to the shared contract:
 * - `shared:<rel>` -> `${base}/api/modules/quiz/shared-assets/${rel}`
 * - `assets/<rel>` (or bare `<rel>`) -> `${base}/api/modules/quiz/decks/${deckId}/assets/${rel}`
 *   (leading `assets/` prefix is stripped once so `/assets/assets/...` never happens)
 * - `https://`, `http://`, or `data:image/` -> passed through directly
 */
export function resolveQuizAssetUrl(
  rawRef: string,
  deckId: string | undefined,
  backendBase: string
): string {
  const trimmed = rawRef.trim();
  if (!trimmed) return "";

  const base = backendBase.replace(/\/+$/, "");

  if (trimmed.startsWith("shared:")) {
    const rel = cleanAssetRelPath(trimmed.slice("shared:".length));
    const encoded = encodeAssetRelPath(rel);
    return encoded ? `${base}/api/modules/quiz/shared-assets/${encoded}` : "";
  }

  if (/^(https?:\/\/|data:image\/)/i.test(trimmed)) {
    return trimmed;
  }

  let normalized = trimmed.replace(/\\/g, "/").replace(/^\.?\//, "");
  if (normalized.startsWith("assets/")) {
    normalized = normalized.slice("assets/".length);
  }

  const rel = cleanAssetRelPath(normalized);
  const encoded = encodeAssetRelPath(rel);
  if (!encoded) return "";

  if (deckId && deckId.trim()) {
    return `${base}/api/modules/quiz/decks/${encodeURIComponent(deckId.trim())}/assets/${encoded}`;
  }
  return "";
}

/**
 * Detect whether an asset reference points to an SVG document.
 */
export function isSvgAssetRef(rawRef: string): boolean {
  const trimmed = rawRef.trim().toLowerCase();
  if (!trimmed) return false;
  if (trimmed.startsWith("data:image/svg+xml")) return true;
  const withoutHash = trimmed.split("#")[0] || "";
  const withoutQuery = withoutHash.split("?")[0] || "";
  return withoutQuery.endsWith(".svg");
}

function hasUnsafeUrlScheme(rawVal: string): boolean {
  const compact = rawVal.replace(/[\u0000-\u0020]+/g, "").toLowerCase();
  return (
    compact.startsWith("javascript:") ||
    compact.startsWith("vbscript:") ||
    compact.startsWith("data:")
  );
}

/**
 * Parse and strictly sanitize an SVG document string into an importable DOM node.
 * Removes executable elements, event handler attributes, unsafe URL schemes,
 * and dangerous inline CSS expressions.
 */
export function sanitizeSvgString(
  rawSvg: string,
  options?: { preserveDimensions?: boolean }
): SVGSVGElement {
  const parser = new DOMParser();
  const doc = parser.parseFromString(rawSvg, "image/svg+xml");
  const parseErr = doc.querySelector("parsererror");
  if (parseErr) {
    throw new Error("Invalid SVG markup");
  }
  const root = doc.documentElement;
  if (!root || root.tagName.toLowerCase() !== "svg") {
    throw new Error("Asset is not a valid SVG document");
  }

  const allNodes = Array.from(root.querySelectorAll("*"));
  for (const node of allNodes) {
    if (BLOCKED_SVG_TAGS.has(node.tagName.toLowerCase())) {
      node.remove();
      continue;
    }
    for (const attr of Array.from(node.attributes)) {
      const nameLower = attr.name.toLowerCase();
      if (nameLower.startsWith("on")) {
        node.removeAttribute(attr.name);
      } else if (
        (nameLower === "href" || nameLower === "xlink:href" || nameLower === "src") &&
        hasUnsafeUrlScheme(attr.value)
      ) {
        node.removeAttribute(attr.name);
      } else if (
        nameLower === "style" &&
        /javascript:|vbscript:|expression\s*\(|@import/i.test(attr.value)
      ) {
        node.removeAttribute(attr.name);
      }
    }
  }

  for (const attr of Array.from(root.attributes)) {
    const nameLower = attr.name.toLowerCase();
    if (nameLower.startsWith("on")) {
      root.removeAttribute(attr.name);
    } else if (
      nameLower === "style" &&
      /javascript:|vbscript:|expression\s*\(|@import/i.test(attr.value)
    ) {
      root.removeAttribute(attr.name);
    }
  }

  let vbWidth = 0;
  let vbHeight = 0;
  const existingViewBox = (root.getAttribute("viewBox") || "").trim();
  if (existingViewBox) {
    const parts = existingViewBox.split(/[\s,]+/).map(Number);
    if (parts.length === 4 && Number.isFinite(parts[2]) && Number.isFinite(parts[3]) && parts[2] > 0 && parts[3] > 0) {
      vbWidth = parts[2];
      vbHeight = parts[3];
    }
  } else {
    const w = parseFloat(root.getAttribute("width") || "");
    const h = parseFloat(root.getAttribute("height") || "");
    if (Number.isFinite(w) && Number.isFinite(h) && w > 0 && h > 0) {
      vbWidth = w;
      vbHeight = h;
      root.setAttribute("viewBox", `0 0 ${w} ${h}`);
    }
  }

  root.setAttribute("preserveAspectRatio", "xMidYMid meet");

  if (options?.preserveDimensions) {
    // Keep explicit intrinsic dimensions from viewBox so SVGs never collapse to 0x0 inside flex containers.
    if (vbWidth > 0 && vbHeight > 0) {
      root.setAttribute("width", String(vbWidth));
      root.setAttribute("height", String(vbHeight));
    } else {
      root.setAttribute("width", "100%");
      root.removeAttribute("height");
    }
  } else {
    root.setAttribute("width", "100%");
    root.setAttribute("height", "100%");
  }

  return document.importNode(root, true) as unknown as SVGSVGElement;
}
