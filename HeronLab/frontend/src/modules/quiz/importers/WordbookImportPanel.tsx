import React, { useEffect, useMemo, useState } from "react";
import {
  api,
  type LLMProfile,
  type OCRProfile,
  type QuizValidationIssue,
} from "../../../api";
import { hostBridge } from "../../../api/hostBridge";
import { FilePickerInput } from "../../../components/FilePickerInput";
import { useI18n } from "../../../i18n";

export interface WordbookImportPanelProps {
  onDraftCreated: (draftId: string) => void;
}

type WordbookWarning = string | QuizValidationIssue | { path?: string; message?: string };

interface WordbookImportResponse {
  draft_id?: string;
  status?: string;
  title?: string;
  items_imported?: number;
  items_count?: number;
  cards_upserted?: number;
  cards_linked?: number;
  cards_count?: number;
  pages_processed?: number;
  ocr_used?: boolean;
  parser?: string;
  warnings?: WordbookWarning[];
  summary?: Record<string, unknown>;
}

const OFFLINE_LLM_VALUE = "offline";

const CONTROL_STYLE: React.CSSProperties = {
  height: 36,
  boxSizing: "border-box",
  margin: 0,
};

const LABEL_STYLE: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 5,
  fontSize: 13,
};

function formatWarning(warning: WordbookWarning): string {
  if (typeof warning === "string") return warning;
  const msg = warning.message || "";
  return warning.path ? `${warning.path}: ${msg}` : msg;
}

function getFileExtension(filePath: string): string {
  const clean = filePath.trim().toLowerCase();
  const dot = clean.lastIndexOf(".");
  return dot >= 0 ? clean.slice(dot + 1) : "";
}

function parseTags(raw: string): string[] {
  return Array.from(
    new Set(
      raw
        .split(",")
        .map((tag) => tag.trim())
        .filter(Boolean)
    )
  );
}

export const WordbookImportPanel: React.FC<WordbookImportPanelProps> = ({
  onDraftCreated,
}) => {
  const { t } = useI18n();
  const isDesktop = hostBridge.isDesktop();

  const [localFile, setLocalFile] = useState<File | null>(null);
  const [filePath, setFilePath] = useState("");
  const [title, setTitle] = useState("");
  const [tagsRaw, setTagsRaw] = useState("");
  const [maxPagesRaw, setMaxPagesRaw] = useState("");

  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [profilesLoading, setProfilesLoading] = useState(true);
  const [profilesError, setProfilesError] = useState("");
  const [ocrProfileId, setOcrProfileId] = useState("");
  const [llmProfileId, setLlmProfileId] = useState("");

  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [result, setResult] = useState<WordbookImportResponse | null>(null);

  useEffect(() => {
    let cancelled = false;
    setProfilesLoading(true);
    setProfilesError("");

    Promise.all([api.listOCRProfiles(), api.listLLMProfiles()])
      .then(([ocrList, llmList]) => {
        if (cancelled) return;
        setOcrProfiles(Array.isArray(ocrList) ? ocrList : []);
        setLlmProfiles(Array.isArray(llmList) ? llmList : []);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setProfilesError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setProfilesLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const fileExt = useMemo(() => getFileExtension(filePath), [filePath]);
  const isPdf = fileExt === "pdf";
  const isTextLike = fileExt === "md" || fileExt === "txt";

  const handleExtract = async () => {
    const trimmedPath = filePath.trim();
    if (!trimmedPath) {
      setErrorMsg(t("quiz.wordbook.selectFileError"));
      return;
    }

    let maxPages: number | null = null;
    const maxPagesTrimmed = maxPagesRaw.trim();
    if (maxPagesTrimmed) {
      const parsed = Number(maxPagesTrimmed);
      if (!Number.isInteger(parsed) || parsed < 1) {
        setErrorMsg(t("quiz.wordbook.maxPagesError"));
        return;
      }
      maxPages = parsed;
    }

    setBusy(true);
    setErrorMsg("");
    setResult(null);

    try {
      const data = (await api.importWordbookLocal({
        file_path: trimmedPath,
        title: title.trim() || null,
        tags: parseTags(tagsRaw),
        ocr_profile_id: ocrProfileId,
        llm_profile_id: llmProfileId,
        max_pages: maxPages,
      })) as WordbookImportResponse;
      setResult(data);

      if (!data.draft_id) {
        setErrorMsg(t("quiz.wordbook.noDraftIdError"));
        return;
      }

      onDraftCreated(data.draft_id);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const warnings = Array.isArray(result?.warnings) ? result.warnings : [];
  const itemCount = result?.items_imported ?? result?.items_count;
  const cardCount =
    result?.cards_upserted ?? result?.cards_count ?? result?.cards_linked;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 12,
        flex: 1,
        minHeight: 0,
        overflow: "auto",
      }}
    >
      {errorMsg && (
        <div className="status-inline status-inline--error" role="alert">
          {errorMsg}
        </div>
      )}

      {profilesError && (
        <div
          className="panel"
          style={{
            padding: "8px 10px",
            fontSize: 12.5,
            color: "var(--warning, #d97706)",
          }}
        >
          {t("quiz.wordbook.profilesError")} ({profilesError})
        </div>
      )}

      <div style={LABEL_STYLE}>
        <span style={{ fontWeight: 600 }}>{t("quiz.wordbook.fileLabel")}</span>
        <FilePickerInput
          file={localFile}
          accept=".pdf,.md,.txt"
          disabled={busy}
          path={filePath}
          onChange={(file) => {
            setLocalFile(file);
            setResult(null);
            setErrorMsg("");
          }}
          onPathChange={(nextPath) => {
            setFilePath(nextPath || "");
            setResult(null);
            setErrorMsg("");
          }}
        />
        {!isDesktop && (
          <input
            type="text"
            value={filePath}
            disabled={busy}
            onChange={(e) => {
              setFilePath(e.target.value);
              setResult(null);
              setErrorMsg("");
            }}
            placeholder={t("quiz.wordbook.pathPlaceholder")}
            style={{ ...CONTROL_STYLE, width: "100%", fontSize: 12.5 }}
          />
        )}
        {filePath.trim() && (
          <span
            className="muted"
            style={{
              fontSize: 12,
              fontFamily: "var(--font-mono, monospace)",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
            title={filePath}
          >
            {filePath}
          </span>
        )}
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: 10,
        }}
      >
        <label style={LABEL_STYLE}>
          <span>{t("quiz.wordbook.deckTitle")}</span>
          <input
            type="text"
            value={title}
            disabled={busy}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={t("quiz.wordbook.deckTitlePlaceholder")}
            style={CONTROL_STYLE}
          />
        </label>

        <label style={LABEL_STYLE}>
          <span>{t("quiz.wordbook.tags")}</span>
          <input
            type="text"
            value={tagsRaw}
            disabled={busy}
            onChange={(e) => setTagsRaw(e.target.value)}
            placeholder={t("quiz.wordbook.tagsPlaceholder")}
            style={CONTROL_STYLE}
          />
        </label>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: 10,
          alignItems: "end",
        }}
      >
        <label style={LABEL_STYLE}>
          <span className="row" style={{ justifyContent: "space-between", gap: 6 }}>
            <span>{t("quiz.wordbook.ocrProfile")}</span>
            <span className="muted" style={{ fontSize: 11.5 }}>
              {isTextLike ? t("quiz.wordbook.ocrSkipped") : t("quiz.wordbook.ocrPdfOnly")}
            </span>
          </span>
          <select
            value={ocrProfileId}
            disabled={busy || profilesLoading || isTextLike}
            onChange={(e) => setOcrProfileId(e.target.value)}
            style={CONTROL_STYLE}
          >
            <option value="">{t("quiz.wordbook.autoDefault")}</option>
            {ocrProfiles.map((profile) => (
              <option key={profile.id} value={profile.id}>
                {profile.name} ({profile.provider_type}
                {profile.is_default ? ", default" : ""})
              </option>
            ))}
          </select>
        </label>

        <label style={LABEL_STYLE}>
          <span>{t("quiz.wordbook.llmProfile")}</span>
          <select
            value={llmProfileId}
            disabled={busy || profilesLoading}
            onChange={(e) => setLlmProfileId(e.target.value)}
            style={CONTROL_STYLE}
          >
            <option value="">{t("quiz.wordbook.autoDefault")}</option>
            <option value={OFFLINE_LLM_VALUE}>{t("quiz.wordbook.offlineParser")}</option>
            {llmProfiles.map((profile) => (
              <option key={profile.id} value={profile.id}>
                {profile.name} ({profile.model})
              </option>
            ))}
          </select>
        </label>

        <label style={LABEL_STYLE}>
          <span className="row" style={{ justifyContent: "space-between", gap: 6 }}>
            <span>{t("quiz.wordbook.maxPages")}</span>
            <span className="muted" style={{ fontSize: 11.5 }}>
              {t("quiz.wordbook.maxPagesHint")}
            </span>
          </span>
          <input
            type="number"
            min={1}
            step={1}
            inputMode="numeric"
            value={maxPagesRaw}
            disabled={busy || isTextLike}
            onChange={(e) => setMaxPagesRaw(e.target.value)}
            placeholder={t("quiz.wordbook.allPagesPlaceholder")}
            style={CONTROL_STYLE}
          />
        </label>
      </div>

      {busy && (
        <div
          className="panel"
          role="status"
          style={{
            padding: "10px 12px",
            fontSize: 13,
            display: "flex",
            alignItems: "center",
            gap: 8,
          }}
        >
          <span style={{ fontWeight: 600 }}>{t("quiz.wordbook.extracting")}</span>
          <span className="muted">
            {isPdf && llmProfileId !== OFFLINE_LLM_VALUE
              ? t("quiz.wordbook.extractingPdfLlm")
              : isPdf
                ? t("quiz.wordbook.extractingPdfOcr")
                : t("quiz.wordbook.extractingText")}
          </span>
        </div>
      )}

      {result && (
        <div className="panel" style={{ padding: "10px 12px", fontSize: 13 }}>
          <div style={{ fontWeight: 600, marginBottom: warnings.length > 0 ? 6 : 0 }}>
            {t("quiz.wordbook.draftCreated")}
            {result.draft_id ? `: ${result.draft_id}` : ""}
            {typeof itemCount === "number" ? ` · ${itemCount} ${t("quiz.itemsUnit")}` : ""}
            {typeof cardCount === "number" ? ` · ${cardCount} ${t("quiz.wordbook.cardsUnit")}` : ""}
            {typeof result.pages_processed === "number"
              ? ` · ${result.pages_processed} ${t("quiz.wordbook.pagesUnit")}`
              : ""}
          </div>
          {warnings.length > 0 && (
            <ul
              style={{
                margin: "4px 0 0",
                paddingLeft: 18,
                color: "var(--warning, #d97706)",
                fontSize: 12.5,
              }}
            >
              {warnings.map((w, idx) => (
                <li key={idx}>{formatWarning(w)}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div
        className="row"
        style={{
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
          marginTop: 4,
          flexWrap: "wrap",
        }}
      >
        <span className="muted" style={{ fontSize: 12 }}>
          {profilesLoading
            ? t("quiz.wordbook.profilesLoading")
            : t("quiz.wordbook.profilesConfigured")
                .replace("{ocr}", String(ocrProfiles.length))
                .replace("{llm}", String(llmProfiles.length))}
        </span>
        <button
          type="button"
          className="primary"
          disabled={busy || !filePath.trim()}
          style={{
            ...CONTROL_STYLE,
            boxShadow: "none",
            transform: "none",
            padding: "0 16px",
          }}
          onClick={() => void handleExtract()}
        >
          {busy ? t("quiz.wordbook.extracting") : t("quiz.wordbook.extractBtn")}
        </button>
      </div>
    </div>
  );
};
