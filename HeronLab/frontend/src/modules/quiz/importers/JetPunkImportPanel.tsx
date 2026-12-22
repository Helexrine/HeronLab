import React, { useState } from "react";
import type { QuizImporterDraftResult } from "../../../api";
import { hostBridge } from "../../../api/hostBridge";
import { FilePickerInput } from "../../../components/FilePickerInput";
import { useI18n } from "../../../i18n";

export interface JetPunkImportPanelProps {
  onDraftCreated: (draftId: string) => void;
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

function extractRetryAfterSeconds(body: unknown): number {
  const detail = (body as { detail?: { retry_after_seconds?: unknown } } | null)?.detail;
  const seconds = detail?.retry_after_seconds;
  return typeof seconds === "number" && seconds > 0 ? seconds : 0;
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
  // Shared optional metadata
  const [deckTitle, setDeckTitle] = useState("");
  const [tagsText, setTagsText] = useState("");

  // Section 1: URL fetch
  const [url, setUrl] = useState("");
  const [fetchingUrl, setFetchingUrl] = useState(false);
  const [antibotBlocked, setAntibotBlocked] = useState(false);
  const [retryMinutes, setRetryMinutes] = useState(0);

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

  const busy = fetchingUrl || importingLocal;

  const handleSuccess = (res: QuizImporterDraftResult) => {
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
          setRetryMinutes(Math.ceil(extractRetryAfterSeconds(parsed) / 60));
          return;
        }
        throw new Error(extractErrorMessage(res.status, parsed, rawText));
      }
      handleSuccess(parsed as QuizImporterDraftResult);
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
      handleSuccess(parsed as QuizImporterDraftResult);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setImportingLocal(false);
    }
  };

  const canImportLocal = Boolean(htmlPath.trim() || htmlFile) && !busy;

  return (
    <>
      <div className="muted">{t("quiz.jetpunk.subtitle")}</div>

      <div className="quiz-settings-grid">
        <label className="field">
          <span className="field-label">{t("quiz.jetpunk.deckTitle")}</span>
          <input
            type="text"
            value={deckTitle}
            disabled={busy}
            placeholder={t("quiz.jetpunk.deckTitlePlaceholder")}
            onChange={(e) => setDeckTitle(e.target.value)}
          />
        </label>
        <label className="field">
          <span className="field-label">{t("quiz.jetpunk.tags")}</span>
          <input
            type="text"
            value={tagsText}
            disabled={busy}
            placeholder={t("quiz.jetpunk.tagsPlaceholder")}
            onChange={(e) => setTagsText(e.target.value)}
          />
        </label>
      </div>

      {errorMsg && <div className="status-inline status-inline--error">{errorMsg}</div>}

      {/* HTTP 422 ANTIBOT_BLOCKED */}
      {antibotBlocked && (
        <div className="quiz-warning-callout" role="alert">
          <div className="quiz-warning-title">{t("quiz.jetpunk.antibotTitle")}</div>
          <div>{t("quiz.jetpunk.antibotDesc")}</div>
          {retryMinutes > 0 && (
            <div className="muted">{t("quiz.jetpunk.cooldown", { minutes: retryMinutes })}</div>
          )}
        </div>
      )}

      {/* HTTP 422 SVG_MISSING */}
      {svgMissingInfo && (
        <div className="quiz-warning-callout" role="alert">
          <div className="quiz-warning-title">{t("quiz.jetpunk.svgMissingTitle")}</div>
          <div>{t("quiz.jetpunk.svgMissingDesc")}</div>
          {svgMissingInfo.svgUrl && (
            <code className="quiz-break-all">{svgMissingInfo.svgUrl}</code>
          )}
        </div>
      )}

      <form className="field" onSubmit={(e) => void handleFetchUrl(e)}>
        <span className="field-label">{t("quiz.jetpunk.sectionUrl")}</span>
        <div className="row">
          <input
            type="text"
            inputMode="url"
            className="quiz-row-grow"
            value={url}
            disabled={busy}
            aria-label={t("quiz.jetpunk.sectionUrl")}
            placeholder="https://www.jetpunk.com/quizzes/..."
            onChange={(e) => setUrl(e.target.value)}
          />
          <button type="submit" className="primary" disabled={busy || !url.trim()}>
            {fetchingUrl ? t("quiz.jetpunk.fetching") : t("quiz.jetpunk.fetchBtn")}
          </button>
        </div>
      </form>

      <div className="field">
        <span className="field-label">{t("quiz.jetpunk.sectionLocal")}</span>
        <div className="muted">{t("quiz.jetpunk.localHint")}</div>
        <div className="row">
          <div className="quiz-row-grow">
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
          >
            {importingLocal
              ? t("quiz.jetpunk.importing")
              : t("quiz.jetpunk.importLocalBtn")}
          </button>
        </div>
      </div>
      <div className="field">
        <span className="field-label">{t("quiz.jetpunk.localSvgLabel")}</span>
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
    </>
  );
};
