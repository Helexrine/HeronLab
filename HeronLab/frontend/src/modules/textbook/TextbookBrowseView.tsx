import React, { useCallback, useEffect, useMemo, useState } from "react";
import { textbookApi, WorkspaceReferencesSummary } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { type ModulePlace, useRememberedScroll } from "../../components/framework/place";
import { useMaterialModules, useModuleName } from "../../components/framework/materials/useMaterialModules";
import { MarkdownReader } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import "./TextbookBrowse.css";

export interface TextbookBrowseViewProps {
  place: ModulePlace;
  workspaceId: string;
  detail: any;
  references: WorkspaceReferencesSummary | null;
  refinedChapters: number;
  onNavigateTab?: (tabId: string, workspaceId?: string) => void;
  isTabVisible?: (tabId: string) => boolean;
  onPublishObsidian: () => void;
  onEnterMaintain: () => void;
  onActivateVersion: (
    chapterNo: string,
    chapterTitle: string,
    version: number
  ) => Promise<void>;
}

interface ChapterEntry {
  chapterNo: string;
  title: string;
  startPage: number;
  endPage: number;
  status: string;
  isRefined: boolean;
  currentVersion: number;
  versions: Array<{
    version: number;
    preset_id?: string;
    kp_count?: number;
    updated_at?: string;
    isCurrent: boolean;
  }>;
}

function buildChapterEntries(detail: any): ChapterEntry[] {
  const toc: any[] = Array.isArray(detail?.toc) ? detail.toc : [];
  const stateChapters = (detail?.state?.chapters || {}) as Record<string, any>;
  return toc.map((ch) => {
    const cno = String(ch.chapter_no);
    const st = stateChapters[cno] || { status: "pending" };
    const currentVer = Number(st.version || 0);
    const isRefined = st.status === "done" || currentVer > 0;
    const history: any[] = Array.isArray(st.versions) ? st.versions : [];
    const versions = isRefined
      ? [
          {
            version: currentVer || 1,
            preset_id: st.preset_id || "",
            kp_count: Number(st.kp_count || 0),
            updated_at: st.updated_at || "",
            isCurrent: true,
          },
          ...[...history]
            .sort((a, b) => Number(b.version || 0) - Number(a.version || 0))
            .map((v) => ({
              version: Number(v.version || 0),
              preset_id: v.preset_id || "",
              kp_count: Number(v.kp_count || 0),
              updated_at: v.updated_at || "",
              isCurrent: false,
            })),
        ]
      : [];
    return {
      chapterNo: cno,
      title: String(ch.title || `Chapter ${cno}`),
      startPage: Number(ch.start_page || 0),
      endPage: Number(ch.end_page || 0),
      status: String(st.status || "pending"),
      isRefined,
      currentVersion: currentVer || (isRefined ? 1 : 0),
      versions,
    };
  });
}

export const TextbookBrowseView: React.FC<TextbookBrowseViewProps> = React.memo(({
  place,
  workspaceId,
  detail,
  references,
  refinedChapters,
  onNavigateTab,
  isTabVisible,
  onPublishObsidian,
  onEnterMaintain,
  onActivateVersion,
}) => {
  const { t, lang } = useI18n();
  const modules = useMaterialModules(isTabVisible);
  const nameOf = useModuleName();
  const chapters = useMemo(() => buildChapterEntries(detail), [detail]);

  const [picked, setPicked] = useState<{ workspaceId: string; chapterNo: string } | null>(null);
  // The one chosen here, else the one left open, else the first refined.
  const selectedChapterNo = useMemo(() => {
    const wanted = [
      picked?.workspaceId === workspaceId ? picked.chapterNo : "",
      place.read("chapter", "", workspaceId),
    ].find((no) => chapters.some((c) => c.chapterNo === no));
    return wanted || (chapters.find((c) => c.isRefined) ?? chapters[0])?.chapterNo || "";
  }, [chapters, picked, workspaceId, place]);
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [mdContent, setMdContent] = useState<string>("");
  const [mdObsUri, setMdObsUri] = useState<string>("");
  const [mdFilePath, setMdFilePath] = useState<string>("");
  const [mdLoading, setMdLoading] = useState<boolean>(false);
  const [mdError, setMdError] = useState<string>("");
  const [activating, setActivating] = useState<boolean>(false);

  useEffect(() => {
    setSelectedVersion(null);
    setMdContent("");
    setMdObsUri("");
    setMdFilePath("");
    setMdError("");
  }, [workspaceId]);

  const selectedChapter = useMemo(
    () => chapters.find((c) => c.chapterNo === selectedChapterNo) ?? null,
    [chapters, selectedChapterNo]
  );

  const fetchChapterMd = useCallback(
    async (cno: string, version: number | null) => {
      if (!workspaceId || !cno) return;
      setMdLoading(true);
      setMdError("");
      try {
        const res = await textbookApi.getChapterMarkdown(
          workspaceId,
          cno,
          version !== null ? version : undefined
        );
        setMdContent(res.exists ? res.markdown : "");
        setMdObsUri(res.obsidian_uri || "");
        setMdFilePath(res.file_path || "");
      } catch (err) {
        setMdContent("");
        setMdObsUri("");
        setMdFilePath("");
        setMdError(err instanceof Error ? err.message : String(err));
      } finally {
        setMdLoading(false);
      }
    },
    [workspaceId]
  );

  useEffect(() => {
    if (!selectedChapter || !selectedChapter.isRefined) {
      setMdContent("");
      setMdObsUri("");
      setMdFilePath("");
      setMdError("");
      setMdLoading(false);
      return;
    }
    let cancelled = false;
    setMdLoading(true);
    setMdError("");
    textbookApi
      .getChapterMarkdown(
        workspaceId,
        selectedChapter.chapterNo,
        selectedVersion !== null ? selectedVersion : undefined
      )
      .then((res) => {
        if (cancelled) return;
        setMdContent(res.exists ? res.markdown : "");
        setMdObsUri(res.obsidian_uri || "");
        setMdFilePath(res.file_path || "");
      })
      .catch((err) => {
        if (cancelled) return;
        setMdContent("");
        setMdObsUri("");
        setMdFilePath("");
        setMdError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setMdLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, selectedChapter?.chapterNo, selectedChapter?.isRefined, selectedChapter?.currentVersion, selectedVersion]);

  useRememberedScroll(place, `${workspaceId}.${selectedChapterNo}`, Boolean(mdContent) && !mdLoading);

  const isViewingHistorical =
    selectedChapter !== null &&
    selectedVersion !== null &&
    selectedVersion !== selectedChapter.currentVersion;

  const versionOptions = useMemo(() => {
    if (!selectedChapter) return [];
    return selectedChapter.versions.map((v) => ({
      value: String(v.version),
      label: v.isCurrent
        ? `v${v.version} (${t("textbook.version.currentBadge")})`
        : `v${v.version}`,
    }));
  }, [selectedChapter, t]);

  const handleActivateSelectedVersion = async () => {
    if (!selectedChapter || selectedVersion === null || !isViewingHistorical || activating) return;
    setActivating(true);
    try {
      await onActivateVersion(
        selectedChapter.chapterNo,
        selectedChapter.title,
        selectedVersion
      );
      setSelectedVersion(null);
      await fetchChapterMd(selectedChapter.chapterNo, null);
    } finally {
      setActivating(false);
    }
  };

  return (
    <div className="panel tb-browse-panel">
      <div className="tb-ref-bar">
        <span className="muted">{t("textbook.references.label")}:</span>
        {!references || references.references.length === 0 ? (
          <span className="muted">{t("textbook.references.empty")}</span>
        ) : (
          <div className="tb-ref-chips">
            {references.references.map((ref) => {
              const owner = modules.find((m) => m.mapping_target?.target_type === ref.target_type);
              return (
                <button
                  key={ref.target_scope_id}
                  type="button"
                  className="tb-ref-chip"
                  // Without the module it only says what refers to the book.
                  disabled={!owner}
                  onClick={() => owner && onNavigateTab?.(owner.id, ref.target_scope_id)}
                  title={ref.target_title}
                >
                  <span>{ref.target_title}</span>
                  <span className="muted">
                    · {ref.distinct_targets} {t("textbook.references.points")}
                  </span>
                  {ref.stale_count > 0 && (
                    <span className="badge syl-badge-stale">
                      {ref.stale_count} {t("textbook.references.stale")}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        )}
        {modules
          .filter((m) => m.mapping_target)
          .map((m) => (
            <button key={m.id} type="button" className="tb-ref-link" onClick={() => onNavigateTab?.(m.id)}>
              {t("textbook.references.goTarget", { target: nameOf(m) })}
            </button>
          ))}
      </div>

      <div className="tb-browse-split">
        <aside className="tb-browse-toc-col" aria-label={lang === "zh" ? "章节目录" : "Chapters"}>
          <div className="tb-browse-toc-head">
            <span>{lang === "zh" ? "章节目录" : "Chapters"}</span>
            <span className="muted">
              {refinedChapters}/{chapters.length}
            </span>
          </div>
          <div className="tb-browse-toc-scroll">
            {chapters.length === 0 ? (
              <div className="tb-browse-toc-empty muted">
                {lang === "zh" ? "暂无章节目录" : "No chapters yet"}
              </div>
            ) : (
              chapters.map((ch) => {
                const isActive = ch.chapterNo === selectedChapterNo;
                const dotClass = ch.isRefined
                  ? "tb-browse-ch-dot is-done"
                  : ch.status === "running" || ch.status === "queued"
                    ? "tb-browse-ch-dot is-running"
                    : "tb-browse-ch-dot";
                return (
                  <button
                    key={ch.chapterNo}
                    type="button"
                    className={`tb-browse-ch-item${isActive ? " is-active" : ""}`}
                    onClick={() => {
                      setPicked({ workspaceId, chapterNo: ch.chapterNo });
                      place.write("chapter", ch.chapterNo, workspaceId);
                      setSelectedVersion(null);
                    }}
                    title={`Ch. ${ch.chapterNo}: ${ch.title}`}
                  >
                    <span className={dotClass} aria-hidden="true" />
                    <span className="tb-browse-ch-text">
                      <span className="tb-browse-ch-label">Ch. {ch.chapterNo}</span>
                      <span className="tb-browse-ch-title">{ch.title}</span>
                    </span>
                    {ch.isRefined && (
                      <span className="tb-browse-ch-ver">v{ch.currentVersion}</span>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </aside>

        <section className="tb-browse-reader-col">
          {!selectedChapter ? (
            <div className="tb-browse-empty">
              <div className="tb-browse-empty-title">
                {lang === "zh" ? "尚未导入章节目录" : "No chapters available yet"}
              </div>
              <button type="button" className="primary" onClick={onEnterMaintain}>
                {lang === "zh" ? "前往维护模式导入" : "Open Maintain"}
              </button>
            </div>
          ) : (
            <>
              <div className="tb-browse-reader-head">
                <div className="tb-browse-reader-title-wrap">
                  <h3 className="tb-browse-reader-title">
                    Ch. {selectedChapter.chapterNo} · {selectedChapter.title}
                  </h3>
                  {(selectedChapter.startPage > 0 || selectedChapter.endPage > 0) && (
                    <div className="tb-browse-reader-meta muted">
                      pp. {selectedChapter.startPage}–{selectedChapter.endPage}
                      {selectedChapter.isRefined
                        ? ` · v${selectedVersion ?? selectedChapter.currentVersion}`
                        : ""}
                    </div>
                  )}
                </div>

                <div className="tb-browse-reader-actions">
                  {selectedChapter.isRefined && selectedChapter.versions.length > 1 && (
                    <CustomSelect
                      compact
                      className="tb-browse-ver-select"
                      ariaLabel={lang === "zh" ? "选择版本" : "Select version"}
                      value={String(selectedVersion ?? selectedChapter.currentVersion)}
                      options={versionOptions}
                      onChange={(val) => {
                        const num = Number(val);
                        if (Number.isFinite(num)) {
                          setSelectedVersion(
                            num === selectedChapter.currentVersion ? null : num
                          );
                        }
                      }}
                    />
                  )}
                  {isViewingHistorical && (
                    <button
                      type="button"
                      className="primary tb-browse-action-btn"
                      disabled={activating}
                      onClick={() => void handleActivateSelectedVersion()}
                    >
                      {activating
                        ? t("textbook.version.activating")
                        : t("textbook.version.activateBtn")}
                    </button>
                  )}
                  <button
                    type="button"
                    className="tb-browse-action-btn"
                    disabled={refinedChapters === 0}
                    onClick={onPublishObsidian}
                  >
                    {t("textbook.syncObsidian")}
                  </button>
                  <button
                    type="button"
                    className="tb-browse-action-btn"
                    onClick={onEnterMaintain}
                  >
                    {lang === "zh" ? "在维护中编辑" : "Edit in Maintain"}
                  </button>
                </div>
              </div>

              {!selectedChapter.isRefined ? (
                <div className="tb-browse-empty">
                  <div className="tb-browse-empty-title">
                    {t("textbook.stepC.notRefined")}
                  </div>
                  <div className="tb-browse-empty-desc muted">
                    {lang === "zh"
                      ? "可在维护模式中选择该章节并运行精炼生成笔记。"
                      : "Switch to Maintain mode to refine this chapter into notes."}
                  </div>
                  <button type="button" className="primary" onClick={onEnterMaintain}>
                    {lang === "zh" ? "进入维护模式精炼" : "Refine in Maintain"}
                  </button>
                </div>
              ) : mdLoading ? (
                <div className="tb-browse-loading muted">
                  {lang === "zh" ? "加载章节内容…" : "Loading chapter content…"}
                </div>
              ) : mdError ? (
                <div className="status-inline status-inline--error">{mdError}</div>
              ) : (
                <MarkdownReader
                  markdown={mdContent}
                  title={`Ch. ${selectedChapter.chapterNo}: ${selectedChapter.title}${
                    isViewingHistorical ? ` (v${selectedVersion})` : ""
                  }`}
                  emptyText={t("textbook.stepC.notRefined")}
                  obsidianUri={mdObsUri || undefined}
                  obsidianLabel={t("common.openObsidian")}
                  filePath={mdFilePath || undefined}
                  maxHeight={600}
                />
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
});
