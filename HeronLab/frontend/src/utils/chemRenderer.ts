import { Molecule } from "openchemlib";

export interface ChemSpec {
  smiles?: string;
  molfile?: string;
  idcode?: string;
  label?: string;
}

export interface ChemRenderOptions {
  width?: number;
  height?: number;
  compact?: boolean;
}

export interface ChemSvgResult {
  svg: string;
  width: number;
  height: number;
}

const MAX_CACHE_ENTRIES = 320;
const svgCache = new Map<string, ChemSvgResult>();

function setCache(key: string, value: ChemSvgResult) {
  if (svgCache.size >= MAX_CACHE_ENTRIES) {
    const firstKey = svgCache.keys().next().value;
    if (firstKey !== undefined) {
      svgCache.delete(firstKey);
    }
  }
  svgCache.set(key, value);
}

/**
 * Parse inline chemical asset_ref prefixes:
 * - `smiles:<SMILES>`
 * - `ocl:<IDCODE>` / `idcode:<IDCODE>`
 */
export function parseChemAssetRef(ref?: string | null): ChemSpec | null {
  const raw = (ref || "").trim();
  if (!raw) return null;
  const lower = raw.toLowerCase();
  if (lower.startsWith("smiles:")) {
    const val = raw.slice("smiles:".length).trim();
    return val ? { smiles: val } : null;
  }
  if (lower.startsWith("ocl:")) {
    const val = raw.slice("ocl:".length).trim();
    return val ? { idcode: val } : null;
  }
  if (lower.startsWith("idcode:")) {
    const val = raw.slice("idcode:".length).trim();
    return val ? { idcode: val } : null;
  }
  return null;
}

export function extractChemSpecFromPayload(payload?: Record<string, unknown> | null): ChemSpec | null {
  if (!payload || typeof payload !== "object") return null;
  const chemRaw = payload.chem;
  if (chemRaw && typeof chemRaw === "object" && !Array.isArray(chemRaw)) {
    const obj = chemRaw as Record<string, unknown>;
    const smiles = typeof obj.smiles === "string" ? obj.smiles.trim() : "";
    const molfile = typeof obj.molfile === "string" ? obj.molfile.trim() : "";
    const idcode = typeof obj.idcode === "string" ? obj.idcode.trim() : "";
    const label = typeof obj.label === "string" ? obj.label.trim() : undefined;
    if (smiles || molfile || idcode) {
      return {
        smiles: smiles || undefined,
        molfile: molfile || undefined,
        idcode: idcode || undefined,
        label,
      };
    }
  }
  if (typeof payload.smiles === "string" && payload.smiles.trim()) {
    return { smiles: payload.smiles.trim() };
  }
  return null;
}

function normalizeChemSvg(rawSvg: string, fallbackW: number, fallbackH: number): ChemSvgResult {
  const clean = rawSvg
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "");

  // Read rendered width/height or viewBox so container never collapses to 0x0
  const vbMatch = clean.match(/viewBox\s*=\s*"([^"]+)"/i);
  const wMatch = clean.match(/\bwidth\s*=\s*"([\d.]+)(?:px)?"/i);
  const hMatch = clean.match(/\bheight\s*=\s*"([\d.]+)(?:px)?"/i);

  let width = wMatch ? Number(wMatch[1]) : fallbackW;
  let height = hMatch ? Number(hMatch[1]) : fallbackH;

  if (vbMatch) {
    const parts = vbMatch[1]
      .trim()
      .split(/[\s,]+/)
      .map(Number);
    if (parts.length === 4 && parts[2] > 0 && parts[3] > 0) {
      width = parts[2];
      height = parts[3];
    }
  }

  if (!Number.isFinite(width) || width <= 0) width = fallbackW;
  if (!Number.isFinite(height) || height <= 0) height = fallbackH;

  let normalized = clean;
  if (!/viewBox\s*=/i.test(normalized)) {
    normalized = normalized.replace(
      /<svg\b/i,
      `<svg viewBox="0 0 ${width} ${height}"`
    );
  }
  if (!/preserveAspectRatio\s*=/i.test(normalized)) {
    normalized = normalized.replace(
      /<svg\b/i,
      `<svg preserveAspectRatio="xMidYMid meet"`
    );
  }

  return { svg: normalized, width, height };
}

/**
 * Render a SMILES / Molfile / OpenChemLib IDCode into a crisp vector SVG string.
 */
export function renderChemToSvg(
  spec: ChemSpec,
  options?: ChemRenderOptions
): ChemSvgResult | null {
  const smiles = (spec.smiles || "").trim();
  const molfile = (spec.molfile || "").trim();
  const idcode = (spec.idcode || "").trim();
  if (!smiles && !molfile && !idcode) return null;

  const compact = Boolean(options?.compact);
  const width = options?.width ?? (compact ? 240 : 420);
  const height = options?.height ?? (compact ? 170 : 260);
  const cacheKey = `${smiles}|${idcode}|${molfile.length}:${molfile.slice(0, 64)}|${width}x${height}|${compact ? 1 : 0}`;
  const cached = svgCache.get(cacheKey);
  if (cached) return cached;

  try {
    let mol: Molecule;
    if (smiles) {
      mol = Molecule.fromSmiles(smiles);
    } else if (idcode) {
      mol = Molecule.fromIDCode(idcode);
    } else {
      mol = Molecule.fromMolfile(molfile);
    }

    // Ensure 2D coordinates exist for clean textbook layout
    mol.inventCoordinates();

    const rawSvg = mol.toSVG(width, height, undefined, {
      autoCrop: true,
      autoCropMargin: compact ? 8 : 14,
      suppressChiralText: false,
      suppressESR: true,
      noStereoProblem: true,
      factorTextSize: compact ? 1.2 : 1.15,
      strokeWidth: compact ? 1.7 : 1.6,
    });

    const result = normalizeChemSvg(rawSvg, width, height);
    setCache(cacheKey, result);
    return result;
  } catch {
    return null;
  }
}

function escapeHtmlAttr(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Render fenced Markdown chemical code blocks (```smiles, ```chem, ```molfile, ```idcode)
 * into clean inline HTML for MarkdownReader and HarnessChatView.
 */
export function renderChemFenceToHtml(fenceLang: string, rawCode: string): string | null {
  const lang = (fenceLang || "").trim().toLowerCase();
  if (!["smiles", "chem", "molfile", "mol", "idcode", "ocl"].includes(lang)) {
    return null;
  }

  const trimmed = rawCode.trim();
  if (!trimmed) return null;

  if (lang === "molfile" || lang === "mol") {
    const rendered = renderChemToSvg({ molfile: trimmed });
    if (!rendered) return null;
    return `<div class="heron-chem-block"><div class="heron-chem-svg">${rendered.svg}</div></div>`;
  }

  // Support optional `# caption` or `label: caption` lines alongside one or more SMILES/IDCode lines
  const lines = trimmed
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);

  let caption = "";
  const entries: Array<{ label?: string; value: string }> = [];

  for (const line of lines) {
    if (line.startsWith("#")) {
      caption = line.replace(/^#+\s*/, "").trim();
      continue;
    }
    if (/^label\s*:/i.test(line)) {
      caption = line.replace(/^label\s*:/i, "").trim();
      continue;
    }
    // Support `SMILES  caption` or `label | SMILES`
    if (line.includes("|") && lang !== "idcode" && lang !== "ocl") {
      const [left, right] = line.split("|", 2).map((s) => s.trim());
      if (left && right) {
        entries.push({ label: left, value: right });
        continue;
      }
    }
    entries.push({ value: line });
  }

  if (entries.length === 0) return null;

  const cards: string[] = [];
  for (const entry of entries) {
    const spec: ChemSpec =
      lang === "idcode" || lang === "ocl"
        ? { idcode: entry.value }
        : { smiles: entry.value };
    const rendered = renderChemToSvg(spec, {
      compact: entries.length > 1,
    });
    if (!rendered) return null;
    const labelHtml = entry.label
      ? `<div class="heron-chem-caption">${escapeHtmlAttr(entry.label)}</div>`
      : "";
    cards.push(
      `<div class="heron-chem-item"><div class="heron-chem-svg">${rendered.svg}</div>${labelHtml}</div>`
    );
  }

  const topCaption = caption
    ? `<div class="heron-chem-caption">${escapeHtmlAttr(caption)}</div>`
    : "";
  const gridClass = entries.length > 1 ? " heron-chem-block--multi" : "";
  return `<div class="heron-chem-block${gridClass}">${cards.join("")}${topCaption}</div>`;
}
