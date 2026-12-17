import React, { useMemo, useState } from "react";
import katex from "katex";
import "katex/dist/katex.min.css";
import { marked } from "marked";
import { useI18n } from "../i18n";

interface MarkdownReaderProps {
  markdown: string;
  title?: string;
  emptyText?: string;
  obsidianUri?: string;
  obsidianLabel?: string;
  maxHeight?: number;
  defaultCollapsed?: boolean;
}

function stripFrontmatter(md: string): string {
  return md.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n*/, "");
}

function renderMarkdownWithKatex(raw: string): string {
  const body = stripFrontmatter(raw);
  const placeholders: string[] = [];
  const stash = (html: string) => {
    const idx = placeholders.length;
    placeholders.push(html);
    return `@@HERON_MATH_${idx}@@`;
  };

  // Protect fenced code blocks and inline code before math substitution
  const codeStash: string[] = [];
  let text = body.replace(/```[\s\S]*?```|`[^`\n]+`/g, (m) => {
    const idx = codeStash.length;
    codeStash.push(m);
    return `@@HERON_CODE_${idx}@@`;
  });

  // Display math $$...$$
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_m, expr: string) => {
    try {
      return stash(
        `<div class="md-math-block">${katex.renderToString(expr.trim(), {
          displayMode: true,
          throwOnError: false,
        })}</div>`
      );
    } catch {
      return stash(`<code>${expr}</code>`);
    }
  });

  // Inline math $...$
  text = text.replace(/(?<!\\)\$([^\n$]+?)(?<!\\)\$/g, (_m, expr: string) => {
    if (!expr.trim()) return _m;
    try {
      return stash(
        katex.renderToString(expr.trim(), {
          displayMode: false,
          throwOnError: false,
        })
      );
    } catch {
      return stash(`<code>${expr}</code>`);
    }
  });

  // Restore code blocks before marked parsing
  text = text.replace(/@@HERON_CODE_(\d+)@@/g, (_m, i) => codeStash[Number(i)] || "");

  let html = marked.parse(text, { gfm: true, breaks: false, async: false }) as string;

  // Restore rendered KaTeX HTML
  html = html.replace(/@@HERON_MATH_(\d+)@@/g, (_m, i) => placeholders[Number(i)] || "");

  // Basic sanitization: strip script tags and inline event handlers
  html = html
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "");

  return html;
}

export const MarkdownReader: React.FC<MarkdownReaderProps> = ({
  markdown,
  title,
  emptyText,
  obsidianUri,
  obsidianLabel,
  maxHeight = 460,
  defaultCollapsed = false,
}) => {
  const { t } = useI18n();
  const [mode, setMode] = useState<"rendered" | "raw">("rendered");
  const [copied, setCopied] = useState(false);
  const [collapsed, setCollapsed] = useState(defaultCollapsed);

  const renderedHtml = useMemo(
    () => (markdown && mode === "rendered" ? renderMarkdownWithKatex(markdown) : ""),
    [markdown, mode]
  );

  const handleCopy = async () => {
    if (!markdown) return;
    try {
      await navigator.clipboard.writeText(markdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard may be unavailable */
    }
  };

  if (!markdown) {
    return <div className="md-reader-empty muted">{emptyText || "-"}</div>;
  }

  return (
    <div className="md-reader">
      <div className="md-reader-toolbar">
        <div className="md-reader-title">{title || ""}</div>
        <div className="action-bar-nowrap">
          <div className="md-mode-group" role="tablist">
            <button
              type="button"
              className="md-mode-btn md-collapse-btn"
              aria-expanded={!collapsed}
              title={collapsed ? t("md.expand") : t("md.collapse")}
              onClick={() => setCollapsed((prev) => !prev)}
            >
              {collapsed ? "▸" : "▾"}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "rendered"}
              className={`md-mode-btn ${mode === "rendered" ? "active" : ""}`}
              onClick={() => setMode("rendered")}
            >
              {t("md.preview")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "raw"}
              className={`md-mode-btn ${mode === "raw" ? "active" : ""}`}
              onClick={() => setMode("raw")}
            >
              {t("md.source")}
            </button>
          </div>
          <button type="button" onClick={handleCopy}>
            {copied ? t("md.copied") : t("md.copy")}
          </button>
          {obsidianUri && (
            <a href={obsidianUri} target="_blank" rel="noreferrer" className="md-obsidian-link">
              {obsidianLabel || t("textbook.stepC.openObsidian")}
            </a>
          )}
        </div>
      </div>

      {!collapsed &&
        (mode === "raw" ? (
          <div className="mono-box md-reader-body" style={{ maxHeight }}>
            {markdown}
          </div>
        ) : (
          <div
            className="md-prose md-reader-body"
            style={{ maxHeight }}
            dangerouslySetInnerHTML={{ __html: renderedHtml }}
          />
        ))}
    </div>
  );
};
