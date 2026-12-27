export interface DerivedSplitSection {
  temp_id: string;
  title: string;
  body: string;
  items: number[];
}

export interface DerivedSplitResult {
  parentSummary: string;
  parentItems: number[];
  children: DerivedSplitSection[];
}

/**
 * Splits Markdown into logical blocks by blank lines while preserving fenced
 * code blocks (``` / ~~~, including smiles / chem) and display math ($$...$$).
 */
export function splitMarkdownBlocks(markdown: string): string[] {
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  const blocks: string[] = [];
  let buf: string[] = [];
  let fenceMarker: string | null = null;
  let inMath = false;

  const flush = () => {
    const text = buf.join("\n").trim();
    if (text) blocks.push(text);
    buf = [];
  };

  for (const line of lines) {
    const trimmed = line.trim();

    if (fenceMarker) {
      buf.push(line);
      if (trimmed.startsWith(fenceMarker) && trimmed.replace(new RegExp(`^\\${fenceMarker[0]}+`), "").trim() === "") {
        fenceMarker = null;
      }
      continue;
    }

    if (inMath) {
      buf.push(line);
      if (trimmed === "$$" || (trimmed.endsWith("$$") && trimmed !== "$$")) {
        inMath = false;
      }
      continue;
    }

    const fenceMatch = trimmed.match(/^(`{3,}|~{3,})/);
    if (fenceMatch) {
      fenceMarker = fenceMatch[1].slice(0, 3);
      buf.push(line);
      continue;
    }

    if (trimmed === "$$") {
      inMath = true;
      buf.push(line);
      continue;
    }

    if (trimmed === "") {
      flush();
      continue;
    }

    // Keep "## Heading" as its own starting boundary if preceded by content
    if (/^##\s+/.test(trimmed) && buf.length > 0) {
      flush();
    }
    buf.push(line);
  }
  flush();
  return blocks;
}

/** Inserts `chunk` before `blockIndex` (0 = start, blocks.length = end). */
export function insertMarkdownAtBlock(markdown: string, blockIndex: number, chunk: string): string {
  const cleanChunk = chunk.trim();
  if (!cleanChunk) return markdown;
  const blocks = splitMarkdownBlocks(markdown);
  if (blocks.length === 0) return cleanChunk;
  const idx = Math.max(0, Math.min(blocks.length, blockIndex));
  const next = [...blocks.slice(0, idx), cleanChunk, ...blocks.slice(idx)];
  return next.join("\n\n");
}

/** Indices of blocks that begin with a level-2 heading (`## `), excluding index 0. */
export function suggestHeadingCuts(blocks: string[]): number[] {
  const cuts: number[] = [];
  for (let i = 0; i < blocks.length; i += 1) {
    if (/^##\s+/.test(blocks[i].trim()) && i > 0) {
      cuts.push(i);
    }
  }
  return cuts;
}

function citedItemNumbers(text: string, validSet: Set<number>): number[] {
  const found: number[] = [];
  const regex = /\[#([0-9,]+)\]/g;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(text)) !== null) {
    for (const part of match[1].split(",")) {
      const n = Number(part.trim());
      if (Number.isInteger(n) && validSet.has(n) && !found.includes(n)) {
        found.push(n);
      }
    }
  }
  return found;
}

function deriveTitle(segmentBlocks: string[], fallbackIndex: number): { title: string; body: string } {
  if (segmentBlocks.length === 0) {
    return { title: `Section ${fallbackIndex}`, body: "" };
  }
  const firstLines = segmentBlocks[0].split("\n");
  const firstLine = firstLines[0].trim();

  if (/^##\s+/.test(firstLine)) {
    const title = firstLine.replace(/^##\s+/, "").trim() || `Section ${fallbackIndex}`;
    const restFirstBlock = firstLines.slice(1).join("\n").trim();
    const restBlocks = restFirstBlock
      ? [restFirstBlock, ...segmentBlocks.slice(1)]
      : segmentBlocks.slice(1);
    return { title, body: restBlocks.join("\n\n").trim() };
  }

  const cleaned = firstLine
    .replace(/^[#>*\-\d.)\s]+/, "")
    .replace(/\*\*/g, "")
    .replace(/\[#[0-9,]+\]/g, "")
    .trim();
  const title = (cleaned ? cleaned.slice(0, 32) : `Section ${fallbackIndex}`).trim();
  return { title, body: segmentBlocks.join("\n\n").trim() };
}

/** Derives parent summary, child sections, and cited item assignments from cut indices. */
export function deriveSectionsFromCuts(
  blocks: string[],
  cuts: number[],
  allItems: { n: number }[]
): DerivedSplitResult {
  const validSet = new Set(allItems.map((it) => it.n));
  const sortedCuts = [...new Set(cuts.filter((c) => c >= 0 && c < blocks.length))].sort((a, b) => a - b);

  if (sortedCuts.length === 0) {
    return {
      parentSummary: blocks.join("\n\n"),
      parentItems: allItems.map((it) => it.n),
      children: [],
    };
  }

  const parentBlocks = blocks.slice(0, sortedCuts[0]);
  const parentSummary = parentBlocks.join("\n\n").trim();

  const children: DerivedSplitSection[] = [];
  const assignedAll = new Set<number>();

  for (let i = 0; i < sortedCuts.length; i += 1) {
    const start = sortedCuts[i];
    const end = i + 1 < sortedCuts.length ? sortedCuts[i + 1] : blocks.length;
    const segBlocks = blocks.slice(start, end);
    const { title, body } = deriveTitle(segBlocks, i + 1);
    const items = citedItemNumbers(segBlocks.join("\n\n"), validSet);
    items.forEach((n) => assignedAll.add(n));
    children.push({
      temp_id: `child_cut_${start}_${i + 1}`,
      title,
      body,
      items,
    });
  }

  const parentItems = allItems.map((it) => it.n).filter((n) => !assignedAll.has(n));
  return { parentSummary, parentItems, children };
}
