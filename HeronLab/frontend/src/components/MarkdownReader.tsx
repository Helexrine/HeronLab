import React, { useEffect, useMemo, useRef, useState } from "react";
import katex from "katex";
import "katex/dist/katex.min.css";
import { marked } from "marked";
import { useI18n } from "../i18n";
import { hostBridge } from "../api/hostBridge";
import { renderChemFenceToHtml } from "../utils/chemRenderer";

interface MarkdownReaderProps {
  markdown: string;
  title?: string;
  emptyText?: string;
  obsidianUri?: string;
  obsidianLabel?: string;
  filePath?: string;
  onRevealInFolder?: () => void;
  maxHeight?: number;
  defaultCollapsed?: boolean;
}

function stripFrontmatter(md: string): string {
  return md.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n*/, "");
}

function renderMarkdownWithKatex(raw: string, backendUrl = ""): string {
  const body = stripFrontmatter(raw);
  const placeholders: string[] = [];
  const stash = (html: string) => {
    const idx = placeholders.length;
    placeholders.push(html);
    return `@@HERON_MATH_${idx}@@`;
  };

  // Protect fenced code blocks and inline code before math substitution;
  // render fenced chemical blocks (```smiles / ```chem / ```molfile / ```idcode) via OpenChemLib.
  const codeStash: string[] = [];
  let text = body.replace(/```([a-zA-Z0-9_-]*)[ \t]*\r?\n([\s\S]*?)```|`[^`\n]+`/g, (m, fenceLang?: string, fenceBody?: string) => {
    if (fenceLang && typeof fenceBody === "string") {
      const chemHtml = renderChemFenceToHtml(fenceLang, fenceBody);
      if (chemHtml) {
        return stash(chemHtml);
      }
    }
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

  if (backendUrl) {
    html = html.replace(
      /(<img\b[^>]*?\bsrc=)(["'])(\/api\/[^"']+)\2/gi,
      `$1$2${backendUrl}$3$2`
    );
  }

  return html;
}

function useDesktopBackendUrl(): string {
  const [backendUrl, setBackendUrl] = useState(() => hostBridge.getCachedBackendUrl());
  useEffect(() => {
    if (hostBridge.isDesktop() && !backendUrl) {
      let active = true;
      void hostBridge.getBackendUrl().then((url) => {
        if (active && url) setBackendUrl(url);
      });
      return () => {
        active = false;
      };
    }
    return undefined;
  }, [backendUrl]);
  return backendUrl;
}

/** Rendered Markdown without the reader's toolbar. */
export const MarkdownBody: React.FC<{ markdown: string; className?: string }> = ({
  markdown,
  className = "",
}) => {
  const backendUrl = useDesktopBackendUrl();
  const html = useMemo(() => renderMarkdownWithKatex(markdown, backendUrl), [markdown, backendUrl]);
  return <div className={`md-prose ${className}`} dangerouslySetInnerHTML={{ __html: html }} />;
};

export const MarkdownReader: React.FC<MarkdownReaderProps> = ({
  markdown,
  title,
  emptyText,
  obsidianUri,
  obsidianLabel,
  filePath,
  onRevealInFolder,
  maxHeight = 460,
  defaultCollapsed = false,
}) => {
  const { t, lang } = useI18n();
  const backendUrl = useDesktopBackendUrl();
  const [mode, setMode] = useState<"rendered" | "raw">("rendered");
  const [collapsed, setCollapsed] = useState(defaultCollapsed);
  const [menuOpen, setMenuOpen] = useState(false);
  const [copiedPath, setCopiedPath] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onMouseDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onMouseDown);
    return () => window.removeEventListener("mousedown", onMouseDown);
  }, [menuOpen]);

  const renderedHtml = useMemo(
    () => (markdown && mode === "rendered" ? renderMarkdownWithKatex(markdown, backendUrl) : ""),
    [markdown, mode, backendUrl]
  );

  const handleCopyPath = async () => {
    if (!filePath) return;
    try {
      await navigator.clipboard.writeText(filePath);
      setCopiedPath(true);
      setTimeout(() => setCopiedPath(false), 1400);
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
        <div className="md-reader-left">
          <button
            type="button"
            className="md-collapse-caret-btn"
            aria-expanded={!collapsed}
            title={collapsed ? t("md.expand") : t("md.collapse")}
            onClick={() => setCollapsed((prev) => !prev)}
          >
            <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
              {collapsed ? (
                <polygon points="17,4 6,12 17,20" />
              ) : (
                <polygon points="4,7 20,7 12,18" />
              )}
            </svg>
          </button>
          {title && <div className="md-reader-title" title={title}>{title}</div>}
        </div>

        <div className="action-bar-nowrap">
          <div className="md-mode-group" role="tablist">
            <div className="md-menu-anchor" ref={menuRef}>
              <button
                type="button"
                className="md-mode-btn md-menu-trigger"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                title={lang === "zh" ? "文档操作" : "Document actions"}
                onClick={() => setMenuOpen((prev) => !prev)}
              >
                <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true">
                  <polygon points="4,7 20,7 12,18" />
                </svg>
              </button>
              {menuOpen && (
                <div className="md-action-menu" role="menu">
                  {obsidianUri && (
                    <a
                      href={obsidianUri}
                      target="_blank"
                      rel="noreferrer"
                      role="menuitem"
                      className="md-action-menu-item"
                      onClick={() => setMenuOpen(false)}
                    >
                      {obsidianLabel || t("textbook.stepC.openObsidian")}
                    </a>
                  )}
                  {onRevealInFolder && (
                    <button
                      type="button"
                      role="menuitem"
                      className="md-action-menu-item"
                      onClick={() => {
                        setMenuOpen(false);
                        onRevealInFolder();
                      }}
                    >
                      {lang === "zh" ? "在文件夹中显示" : "Reveal in folder"}
                    </button>
                  )}
                  {filePath && (
                    <>
                      <div className="md-action-menu-path" title={filePath}>
                        {filePath}
                      </div>
                      <button
                        type="button"
                        role="menuitem"
                        className="md-action-menu-item"
                        onClick={() => void handleCopyPath()}
                      >
                        {copiedPath
                          ? lang === "zh"
                            ? "已复制路径"
                            : "Path copied"
                          : lang === "zh"
                          ? "复制文件路径"
                          : "Copy file path"}
                      </button>
                    </>
                  )}
                  {!obsidianUri && !onRevealInFolder && !filePath && (
                    <div className="md-action-menu-empty muted">
                      {lang === "zh" ? "暂无关联文件操作" : "No file actions"}
                    </div>
                  )}
                </div>
              )}
            </div>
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
