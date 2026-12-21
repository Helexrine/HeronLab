import React, { useCallback, useState } from "react";
import { hostBridge } from "../../../api/hostBridge";
import { FilePickerInput } from "../../../components/FilePickerInput";
import { useI18n } from "../../../i18n";

export interface JetPunkImportPanelProps {
  onDraftCreated: (draftId: string) => void;
}

interface JetPunkImportResponse {
  draft_id: string;
  title?: string;
  item_count?: number;
  items_imported?: number;
  warnings?: Array<{ path?: string; message?: string } | string>;
  has_svg?: boolean;
}

function parseTags(raw: string): string[] {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function isErrorCodePayload(
  status: number,
  body: unknown,
  rawText: string,
  code: string
): boolean {
  if (status !== 422) return false;
  if (rawText.includes(code)) return true;
  if (body && typeof body === "object") {
    const rec = body as Record<string, unknown>;
    if (rec.code === code) return true;
    const detail = rec.detail;
    if (typeof detail === "string" && detail.includes(code)) return true;
    if (detail && typeof detail === "object") {
      const det = detail as Record<string, unknown>;
      if (det.code === code) return true;
    }
  }
  return false;
}

function extractErrorDetailField(body: unknown, field: string): string {
  if (!body || typeof body !== "object") return "";
  const rec = body as Record<string, unknown>;
  if (typeof rec[field] === "string" && (rec[field] as string).trim()) {
    return (rec[field] as string).trim();
  }
  const detail = rec.detail;
  if (detail && typeof detail === "object") {
    const det = detail as Record<string, unknown>;
    if (typeof det[field] === "string" && (det[field] as string).trim()) {
      return (det[field] as string).trim();
    }
  }
  return "";
}

function extractErrorMessage(status: number, body: unknown, rawText: string): string {
  if (body && typeof body === "object") {
    const rec = body as Record<string, unknown>;
    const detail = rec.detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (detail && typeof detail === "object") {
      const det = detail as Record<string, unknown>;
      if (typeof det.message === "string" && det.message.trim()) return det.message;
    }
    if (typeof rec.message === "string" && rec.message.trim()) return rec.message;
  }
  return rawText.trim() || `HTTP ${status}`;
}

export const JetPunkImportPanel: React.FC<JetPunkImportPanelProps> = ({
  onDraftCreated,
}) => {
  const { t } = useI18n();
  const tr = useCallback(
    (key: string, fallback: string) => {
      const value = (t as (k: string) => string)(key);
      return value && value !== key ? value : fallback;
    },
    [t]
  );

  // Shared optional metadata
  const [deckTitle, setDeckTitle] = useState("");
  const [tagsText, setTagsText] = useState("");

  // Section 1: URL fetch
  const [url, setUrl] = useState("");
  const [fetchingUrl, setFetchingUrl] = useState(false);
  const [antibotBlocked, setAntibotBlocked] = useState(false);

  // Section 2: Local HTML import
  const [htmlFile, setHtmlFile] = useState<File | null>(null);
  const [htmlPath, setHtmlPath] = useState("");
  const [svgFile, setSvgFile] = useState<File | null>(null);
  const [svgPath, setSvgPath] = useState("");
  const [svgMissingInfo, setSvgMissingInfo] = useState<{
    message: string;
    svgUrl: string;
  } | null>(null);
  const [importingLocal, setImportingLocal] = useState(false);

  // Feedback
  const [errorMsg, setErrorMsg] = useState("");
  const [summaryMsg, setSummaryMsg] = useState("");

  const busy = fetchingUrl || importingLocal;

  const handleSuccess = (res: JetPunkImportResponse) => {
    const count =
      typeof res.item_count === "number"
        ? res.item_count
        : typeof res.items_imported === "number"
          ? res.items_imported
          : null;
    const warnCount = Array.isArray(res.warnings) ? res.warnings.length : 0;
    const parts = [
      `${tr("quiz.jetpunk.draftCreated", "Draft created")}: ${res.title || res.draft_id}`,
    ];
    if (count !== null) parts.push(`${count} ${tr("quiz.itemsUnit", "items")}`);
    if (warnCount > 0) parts.push(`${warnCount} ${tr("quiz.jetpunk.warningsUnit", "warnings")}`);
    setSummaryMsg(parts.join(" · "));
    setAntibotBlocked(false);
    setSvgMissingInfo(null);
    setErrorMsg("");
    onDraftCreated(res.draft_id);
  };

  const handleFetchUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedUrl = url.trim();
    if (!trimmedUrl || busy) return;
    setFetchingUrl(true);
    setErrorMsg("");
    setSummaryMsg("");
    setAntibotBlocked(false);
    setSvgMissingInfo(null);
    try {
      const base = await hostBridge.getBackendUrl();
      const res = await fetch(`${base}/api/modules/quiz/importers/jetpunk/fetch-url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: trimmedUrl,
          title: deckTitle.trim() || undefined,
          tags: parseTags(tagsText),
        }),
      });
      const rawText = await res.text();
      let parsed: unknown = null;
      try {
        parsed = rawText ? JSON.parse(rawText) : null;
      } catch {
        parsed = null;
      }
      if (!res.ok) {
        if (isErrorCodePayload(res.status, parsed, rawText, "ANTIBOT_BLOCKED")) {
          setAntibotBlocked(true);
          return;
        }
        throw new Error(extractErrorMessage(res.status, parsed, rawText));
      }
      handleSuccess(parsed as JetPunkImportResponse);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setFetchingUrl(false);
    }
  };

  const handleImportLocal = async () => {
    const trimmedPath = htmlPath.trim();
    const trimmedSvgPath = svgPath.trim();
    if ((!trimmedPath && !htmlFile) || busy) return;
    setImportingLocal(true);
    setErrorMsg("");
    setSummaryMsg("");
    setSvgMissingInfo(null);
    try {
      const base = await hostBridge.getBackendUrl();
      const payload: Record<string, unknown> = {
        title: deckTitle.trim() || undefined,
        tags: parseTags(tagsText),
      };
      if (url.trim()) {
        payload.source_url = url.trim();
      }
      if (trimmedPath) {
        payload.file_path = trimmedPath;
      } else if (htmlFile) {
        payload.html_content = await htmlFile.text();
        payload.filename = htmlFile.name;
      }
      if (trimmedSvgPath) {
        payload.svg_path = trimmedSvgPath;
      }
      const res = await fetch(`${base}/api/modules/quiz/importers/jetpunk/import-local`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const rawText = await res.text();
      let parsed: unknown = null;
      try {
        parsed = rawText ? JSON.parse(rawText) : null;
      } catch {
        parsed = null;
      }
      if (!res.ok) {
        if (isErrorCodePayload(res.status, parsed, rawText, "SVG_MISSING")) {
          setSvgMissingInfo({
            message: extractErrorMessage(res.status, parsed, rawText),
            svgUrl: extractErrorDetailField(parsed, "svg_url"),
          });
          return;
        }
        throw new Error(extractErrorMessage(res.status, parsed, rawText));
      }
      handleSuccess(parsed as JetPunkImportResponse);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setImportingLocal(false);
    }
  };

  const canImportLocal = Boolean(htmlPath.trim() || htmlFile) && !busy;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12, overflow: "auto" }}>
      <div className="muted" style={{ fontSize: 12.5 }}>
        {tr(
          "quiz.jetpunk.subtitle",
          "Import a JetPunk quiz into a local reviewable draft. Nothing is written back to JetPunk."
        )}
      </div>

      {/* Optional shared deck metadata */}
      <div
        className="row"
        style={{ gap: 10, flexWrap: "wrap", alignItems: "flex-end" }}
      >
        <label style={{ flex: "1 1 220px", display: "flex", flexDirection: "column", gap: 4, fontSize: 12.5 }}>
          <span className="muted">{tr("quiz.jetpunk.deckTitle", "Deck Title (optional)")}</span>
          <input
            type="text"
            value={deckTitle}
            disabled={busy}
            placeholder={tr("quiz.jetpunk.deckTitlePlaceholder", "Auto-detected from quiz page")}
            onChange={(e) => setDeckTitle(e.target.value)}
            style={{ height: 36, boxSizing: "border-box", margin: 0 }}
          />
        </label>
        <label style={{ flex: "1 1 200px", display: "flex", flexDirection: "column", gap: 4, fontSize: 12.5 }}>
          <span className="muted">{tr("quiz.jetpunk.tags", "Tags (comma-separated, optional)")}</span>
          <input
            type="text"
            value={tagsText}
            disabled={busy}
            placeholder="geography, map"
            onChange={(e) => setTagsText(e.target.value)}
            style={{ height: 36, boxSizing: "border-box", margin: 0 }}
          />
        </label>
      </div>

      {/* Feedback messages */}
      {errorMsg && (
        <div className="status-inline status-inline--error" style={{ fontSize: 12.5 }}>
          {errorMsg}
        </div>
      )}
      {summaryMsg && (
        <div className="status-inline status-inline--ok" style={{ fontSize: 12.5 }}>
          {summaryMsg}
        </div>
      )}

      {/* Anti-bot warning callout (HTTP 422 ANTIBOT_BLOCKED) */}
      {antibotBlocked && (
        <div
          className="panel"
          role="alert"
          style={{
            padding: 12,
            borderColor: "#d97706",
            background: "rgba(245, 158, 11, 0.12)",
            display: "flex",
            flexDirection: "column",
            gap: 6,
            fontSize: 13,
          }}
        >
          <div style={{ fontWeight: 700, color: "#b45309" }}>
            {tr(
              "quiz.jetpunk.antibotTitle",
              "Blocked by JetPunk Anti-Bot / CAPTCHA Protection"
            )}
          </div>
          <div style={{ lineHeight: 1.5 }}>
            {tr(
              "quiz.jetpunk.antibotDesc",
              "Automated fetching was blocked by JetPunk's anti-bot verification. Please open the quiz page in your browser, save the page locally as an .html file (Ctrl+S), and import it using Section 2 below."
            )}
          </div>
        </div>
      )}

      {/* Missing map SVG callout (HTTP 422 SVG_MISSING) */}
      {svgMissingInfo && (
        <div
          className="panel"
          role="alert"
          style={{
            padding: 12,
            borderColor: "#d97706",
            background: "rgba(245, 158, 11, 0.12)",
            display: "flex",
            flexDirection: "column",
            gap: 6,
            fontSize: 13,
          }}
        >
          <div style={{ fontWeight: 700, color: "#b45309" }}>
            {tr("quiz.jetpunk.svgMissingTitle", "Map SVG Not Found / 缺少地图 SVG")}
          </div>
          <div style={{ lineHeight: 1.5 }}>
            {tr(
              "quiz.jetpunk.svgMissingDescZh",
              "未在 HTML 中找到地图 SVG（可能是在点击“Start Quiz”前保存的页面）。请在浏览器点击“Start Quiz”后重新另存为 HTML，或在下方「本地地图 SVG（可选）」中选择对应的 .svg 文件后重试。"
            )}
          </div>
          <div style={{ lineHeight: 1.5 }} className="muted">
            {tr(
              "quiz.jetpunk.svgMissingDescEn",
              'No map SVG was found in the HTML (the page may have been saved before clicking "Start Quiz"). Click "Start Quiz" before saving the page, or select a local .svg file in "Local Map SVG (optional)" below and try again.'
            )}
          </div>
          {svgMissingInfo.svgUrl && (
            <div style={{ fontSize: 12, wordBreak: "break-all" }}>
              <span className="muted">SVG URL: </span>
              <code>{svgMissingInfo.svgUrl}</code>
            </div>
          )}
        </div>
      )}

      {/* Section 1: Fetch from URL */}
      <form
        className="panel"
        onSubmit={(e) => void handleFetchUrl(e)}
        style={{ padding: 12, display: "flex", flexDirection: "column", gap: 8 }}
      >
        <strong style={{ fontSize: 13.5 }}>
          {tr("quiz.jetpunk.sectionUrl", "1. Fetch from JetPunk URL")}
        </strong>
        <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <input
            type="url"
            value={url}
            disabled={busy}
            placeholder="https://www.jetpunk.com/quizzes/..."
            onChange={(e) => setUrl(e.target.value)}
            style={{ flex: "1 1 260px", height: 36, boxSizing: "border-box", margin: 0 }}
          />
          <button
            type="submit"
            className="primary"
            disabled={busy || !url.trim()}
            style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
          >
            {fetchingUrl
              ? tr("quiz.jetpunk.fetching", "Fetching...")
              : tr("quiz.jetpunk.fetchBtn", "Fetch URL to Draft")}
          </button>
        </div>
      </form>

      {/* Section 2: Import local HTML */}
      <div
        className="panel"
        style={{
          padding: 12,
          display: "flex",
          flexDirection: "column",
          gap: 8,
          borderColor: antibotBlocked || svgMissingInfo ? "#d97706" : undefined,
        }}
      >
        <strong style={{ fontSize: 13.5 }}>
          {tr("quiz.jetpunk.sectionLocal", "2. Import Saved Local HTML")}
        </strong>
        <div className="muted" style={{ fontSize: 12 }}>
          {tr(
            "quiz.jetpunk.localHint",
            "Fallback when URL fetching is blocked. Choose a saved .html or .htm quiz page."
          )}
        </div>
        <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <div style={{ flex: "1 1 260px", minWidth: 0 }}>
            <FilePickerInput
              file={htmlFile}
              path={htmlPath}
              accept=".html,.htm"
              disabled={busy}
              onChange={(f) => {
                setHtmlFile(f);
                setSvgMissingInfo(null);
              }}
              onPathChange={(p) => {
                setHtmlPath(p || "");
                setSvgMissingInfo(null);
              }}
            />
          </div>
          <button
            type="button"
            className="primary"
            disabled={!canImportLocal}
            onClick={() => void handleImportLocal()}
            style={{ height: 36, boxSizing: "border-box", margin: 0, boxShadow: "none" }}
          >
            {importingLocal
              ? tr("quiz.jetpunk.importing", "Importing...")
              : tr("quiz.jetpunk.importLocalBtn", "Import HTML to Draft")}
          </button>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <span className="muted" style={{ fontSize: 12 }}>
            {tr("quiz.jetpunk.localSvgLabel", "Local Map SVG (optional) / 本地地图 SVG（可选）")}
          </span>
          <FilePickerInput
            file={svgFile}
            path={svgPath}
            accept=".svg"
            disabled={busy}
            onChange={(f) => {
              setSvgFile(f);
              setSvgMissingInfo(null);
            }}
            onPathChange={(p) => {
              setSvgPath(p || "");
              setSvgMissingInfo(null);
            }}
          />
        </div>
      </div>
    </div>
  );
};
