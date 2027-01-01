import React, { useEffect, useMemo, useRef, useState } from "react";
import { quizApi, type QuizDeckSummary } from "./api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { hasJobBanner, JobBanner } from "../../components/framework/JobBanner";
import { GridNavigator, useGridSelection } from "../../components/framework/GridNavigator";
import { PageHeader } from "../../components/framework/PageHeader";
import { resetSnapBoardLayout, SnapBoard } from "../../components/framework/SnapBoard";
import type {
  NavigationItem,
  SnapBlockDef,
  SnapRow,
} from "../../components/framework/types";
import { useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { QuizCreateForm } from "./QuizCreateForm";
import { QuizDeckSettingsModal } from "./QuizDeckSettingsModal";
import { isFlashOnly } from "./modes/registry";
import { notifyQuizMutated } from "./quizEvents";
import {
  QuizDeckCounts,
  QuizOverviewPanel,
  QuizTags,
} from "./QuizHomePanels";
import { pauseReviewWithUndo } from "./quizUndo";
import "./quiz.css";
import "./quizHub.css";
import { QuizImportDialog } from "./QuizImportDialog";
import { ModuleSettingsButton } from "../../components/framework/ModuleSettingsButton";
import { QuizSettingsPanel } from "./QuizSettingsPanel";
import { QuizPlayerView, type QuizPlayerMode } from "./QuizPlayerView";
import { useQuizLibrary } from "./useQuizLibrary";
import { useRememberedScroll } from "../../components/framework/place";
import {
  getDeckI18nMap,
  resolveDeckDescription,
  resolveDeckTitle,
} from "./utils/quizI18n";
import { getDeckKind, QUIZ_KIND_LABEL_KEYS, type QuizKind } from "./utils/quizKind";

type GroupByOption = "none" | "kind" | "source_type";

interface DeckNavItem extends NavigationItem {
  deck: QuizDeckSummary;
}

// SnapBoard stores layouts by these ids, so renaming them resets saved layouts.
const BOARD_ID = "quiz-home";
/** Import jobs belong to no deck yet, so they share this id. */
const IMPORT_JOBS_ID = "quiz-import";
const DEFAULT_ROWS: SnapRow[] = [
  { type: "split", left: ["overview"], right: "quiz-decks", leftShare: 0.27 },
];

/** Renames a deck, along with its localized title in the current language. */
async function renameDeck(deck: QuizDeckSummary, title: string, lang: string) {
  const i18n = deck.meta?.i18n as Record<string, { title?: unknown }> | undefined;
  const localized = i18n?.[lang];
  const hasLocalizedTitle =
    typeof localized?.title === "string" && localized.title.trim() !== "";
  await quizApi.updateQuizDeck(deck.id, {
    title,
    ...(hasLocalizedTitle && {
      meta: { ...deck.meta, i18n: { ...i18n, [lang]: { ...localized, title } } },
    }),
  });
}

async function downloadDeckJson(deck: QuizDeckSummary) {
  const payload = await quizApi.exportQuizDeck(deck.id, true);
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" })
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = `${deck.slug || deck.id}.quiz.json`;
  link.click();
  URL.revokeObjectURL(url);
}

export const QuizToolPage: React.FC<HeronModuleProps> = ({
  settings,
  onUpdateSettings,
  onOpenArchive,
  onActiveWorkspaceChange,
  reloadToken,
  place,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
  reviewAvailable = false,
}) => {
  const { lang, t } = useI18n();
  const { decks, folders, pendingDraftCount, loading, error, reload } =
    useQuizLibrary(reloadToken);
  const { jobs, reload: reloadJobs } = useJobs(IMPORT_JOBS_ID, {
    onFinished: () => void reload(),
  });

  /** The deck that the Agent dock works on. */
  const [activeId, setActiveId] = useState("");
  const [player, setPlayer] = useState<{
    deckId: string;
    mode: QuizPlayerMode;
    /** The question to scroll to in the manage view. */
    focusItemId?: string;
  } | null>(null);
  const [settingsDeckId, setSettingsDeckId] = useState("");
  const [creating, setCreating] = useState(false);
  const [archiveOpen, setArchiveOpen] = useState(false);
  /** Source shown first in the import window; null while it is closed. */
  const [importFrom, setImportFrom] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [layoutResetSignal, setLayoutResetSignal] = useState(0);

  const [searchText, setSearchText] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [tagFilter, setTagFilter] = useState("all");
  const [groupBy, setGroupBy] = useState<GroupByOption>("none");

  const items = useMemo<DeckNavItem[]>(
    () =>
      decks.map((deck) => ({
        id: deck.id,
        title: resolveDeckTitle(deck, lang),
        folderId: deck.folder_id ?? "",
        sortOrder: deck.sort_order ?? 0,
        badgeText: t(QUIZ_KIND_LABEL_KEYS[getDeckKind(deck)]),
        deck,
      })),
    [decks, lang, t]
  );
  const [selection, setSelection] = useGridSelection(items, folders);

  const findDeck = (id: string | undefined) => decks.find((d) => d.id === id) ?? null;
  const checkedDecks = decks.filter((d) => selection.itemIds.has(d.id));
  const onlyDeck = checkedDecks.length === 1 ? checkedDecks[0] : null;
  const playerDeck = findDeck(player?.deckId);
  const activeDeck = playerDeck ?? findDeck(activeId);
  const overviewDeck =
    checkedDecks.length > 1 || selection.folderIds.size > 0 ? null : onlyDeck ?? activeDeck;

  // "item:<id>" comes from another page asking to see where one question lives.
  useEffect(() => {
    if (!initialWorkspaceId?.startsWith("item:")) return;
    const itemId = initialWorkspaceId.slice("item:".length);
    void quizApi
      .getQuizItem(itemId)
      .then(({ deck }) => {
        setActiveId(deck.id);
        setPlayer({ deckId: deck.id, mode: "manage", focusItemId: itemId });
      })
      .catch((err: unknown) =>
        setActionError(err instanceof Error ? err.message : String(err))
      )
      .finally(() => onConsumeInitialWorkspace?.());
  }, [initialWorkspaceId, onConsumeInitialWorkspace]);

  useEffect(() => {
    if (!initialWorkspaceId || !decks.some((d) => d.id === initialWorkspaceId)) return;
    setActiveId(initialWorkspaceId);
    onConsumeInitialWorkspace?.();
  }, [initialWorkspaceId, decks, onConsumeInitialWorkspace]);

  useEffect(() => {
    onActiveWorkspaceChange?.(
      activeDeck && {
        moduleType: "quiz",
        workspaceId: activeDeck.id,
        workspaceTitle: resolveDeckTitle(activeDeck, lang),
      }
    );
  }, [activeDeck, lang, onActiveWorkspaceChange]);

  // The deck left open is selected again, unless another page asked for one.
  const restoredRef = useRef(Boolean(initialWorkspaceId));
  useEffect(() => {
    if (restoredRef.current || !decks.length) return;
    restoredRef.current = true;
    const left = place.read("item", "");
    if (!decks.some((d) => d.id === left)) return;
    selectDeck(left);
    // Only the list of questions is reopened; a quiz in progress is not.
    if (place.read<string>("view", "") === "manage") openPlayer(left, "manage");
  }, [decks]);

  function selectDeck(deckId: string) {
    setSelection({ itemIds: new Set([deckId]), folderIds: new Set() });
    setActiveId(deckId);
    place.write("item", deckId);
  }

  function openPlayer(deckId: string, mode: QuizPlayerMode) {
    setActiveId(deckId);
    place.write("item", deckId);
    place.write("view", mode === "manage" ? "manage" : "");
    setPlayer({ deckId, mode });
  }

  const checkTitle = (title: string, exceptId?: string) => {
    const wanted = title.trim().toLowerCase();
    return decks.some((d) => d.id !== exceptId && d.title.trim().toLowerCase() === wanted)
      ? t("quiz.home.duplicateTitle", { title: title.trim() })
      : "";
  };

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setActionError("");
    try {
      await action();
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  useRememberedScroll(place, player ? "" : "home", !loading);

  if (player && playerDeck) {
    return (
      <QuizPlayerView
        deck={playerDeck}
        initialMode={player.mode}
        focusItemId={player.focusItemId}
        reviewAvailable={reviewAvailable}
        onBack={() => {
          setPlayer(null);
          place.write("view", "");
          notifyQuizMutated();
        }}
        onDeckStatsChanged={() => notifyQuizMutated()}
      />
    );
  }

  // Filters ---------------------------------------------------------------

  const query = searchText.trim().toLowerCase();
  const isFiltering = query !== "" || typeFilter !== "all" || tagFilter !== "all";
  const matchesDeck = ({ deck }: DeckNavItem) => {
    if (typeFilter !== "all" && getDeckKind(deck) !== typeFilter) return false;
    if (tagFilter !== "all" && !(deck.tags ?? []).includes(tagFilter)) return false;
    const i18n = getDeckI18nMap(deck.meta);
    return [
      deck.title,
      deck.description,
      i18n.zh?.title,
      i18n.zh?.description,
      i18n.en?.title,
      i18n.en?.description,
      ...(deck.tags ?? []),
    ].some((text) => (text ?? "").toLowerCase().includes(query));
  };
  const unique = (values: string[]) => Array.from(new Set(values.filter(Boolean))).sort();
  const allKinds = unique(decks.map(getDeckKind)) as QuizKind[];
  const allTags = unique(decks.flatMap((d) => d.tags ?? []));

  const filterBar = (
    <>
      <input
        type="text"
        value={searchText}
        placeholder={t("quiz.filter.searchPlaceholder")}
        aria-label={t("quiz.filter.searchPlaceholder")}
        onChange={(e) => setSearchText(e.target.value)}
      />
      <CustomSelect
        value={typeFilter}
        onChange={setTypeFilter}
        ariaLabel={t("quiz.filter.allTypes")}
        options={[
          { value: "all", label: t("quiz.filter.allTypes") },
          ...allKinds.map((kind) => ({ value: kind, label: t(QUIZ_KIND_LABEL_KEYS[kind]) })),
        ]}
      />
      {allTags.length > 0 && (
        <CustomSelect
          value={tagFilter}
          onChange={setTagFilter}
          ariaLabel={t("quiz.filter.allTags")}
          options={[
            { value: "all", label: t("quiz.filter.allTags") },
            ...allTags.map((tag) => ({ value: tag, label: `#${tag}` })),
          ]}
        />
      )}
      <CustomSelect
        value={groupBy}
        onChange={(val) => setGroupBy(val as GroupByOption)}
        ariaLabel={t("quiz.group.none")}
        options={[
          { value: "none", label: t("quiz.group.none") },
          { value: "kind", label: t("quiz.group.byType") },
          { value: "source_type", label: t("quiz.group.bySource") },
        ]}
      />
    </>
  );

  // Deck library ----------------------------------------------------------

  const checkedIds = () => checkedDecks.map((d) => d.id);
  const addDecksToReview = async () => {
    const res = await quizApi.changeQuizReview("add", { deck_ids: checkedIds() });
    setNotice(
      res.changed.length > 0
        ? t("quiz.review.addedCount", { count: res.changed.length })
        : t("quiz.review.alreadyAdded")
    );
    notifyQuizMutated();
  };
  const pauseDecks = async () => {
    await pauseReviewWithUndo(t, "quiz-pause", { deck_ids: checkedIds() });
    setNotice("");
    notifyQuizMutated();
  };

  const deckActions = (
    <>
      <button
        type="button"
        className="primary grid-nav-btn"
        disabled={!onlyDeck || busy}
        onClick={() => onlyDeck && openPlayer(onlyDeck.id, "quiz")}
      >
        {t("quiz.home.startQuiz")}
      </button>
      {reviewAvailable && (
        <>
          <button
            type="button"
            className="grid-nav-btn"
            disabled={checkedDecks.every(isFlashOnly) || busy}
            onClick={() => void run(addDecksToReview)}
          >
            {t("quiz.review.addDeck")}
          </button>
          <button
            type="button"
            className="grid-nav-btn"
            disabled={!checkedDecks.some((d) => d.review_count) || busy}
            onClick={() => void run(pauseDecks)}
          >
            {t("quiz.review.pauseDeck")}
          </button>
        </>
      )}
      <button
        type="button"
        className="grid-nav-btn"
        disabled={!onlyDeck || busy}
        onClick={() => onlyDeck && void run(() => downloadDeckJson(onlyDeck))}
      >
        {t("quiz.exportBtn")}
      </button>
    </>
  );

  const library = (
    <GridNavigator<DeckNavItem>
      config={{
        moduleType: "quiz",
        title: t("quiz.home.library"),
        items,
        folders,
        activeId,
        emptyText: loading ? t("common.loading") : t("quiz.empty"),
        onSelect: setActiveId,
        onCreateItemClick: () => setCreating((v) => !v),
        createItemTitle: t("quiz.create.submit"),
        createFormNode: creating && (
          <QuizCreateForm
            checkTitle={checkTitle}
            onCancel={() => setCreating(false)}
            onCreated={async (deck) => {
              await reload();
              setCreating(false);
              selectDeck(deck.id);
            }}
          />
        ),
        onFoldersChanged: reload,
      }}
      selection={selection}
      onSelectionChange={(next) => {
        setSelection(next);
        const only = next.itemIds.size === 1 && !next.folderIds.size ? [...next.itemIds][0] : "";
        place.write("item", only);
      }}
      onOpen={(id) => openPlayer(id, "quiz")}
      renameItemTitle={t("quiz.home.renameDeck")}
      onRenameItem={async (id, name) => {
        const problem = checkTitle(name, id);
        if (problem) throw new Error(problem);
        const deck = findDeck(id);
        if (!deck) return;
        await renameDeck(deck, name, lang);
        await reload();
      }}
      formatItemCount={(count) => t("quiz.home.deckCount", { count })}
      filter={
        isFiltering
          ? {
              matchesItem: matchesDeck,
              matchesFolder: (folder) =>
                typeFilter === "all" &&
                tagFilter === "all" &&
                folder.name.toLowerCase().includes(query),
            }
          : undefined
      }
      groupBy={
        groupBy === "none"
          ? undefined
          : ({ deck }) =>
              groupBy === "kind"
                ? t(QUIZ_KIND_LABEL_KEYS[getDeckKind(deck)])
                : deck.source_type || "manual"
      }
      filterBar={filterBar}
      busy={busy}
      itemActions={deckActions}
      itemDangerActions={
        <button
          type="button"
          className="danger grid-nav-btn"
          disabled={checkedDecks.length === 0 || busy}
          onClick={() => setArchiveOpen(true)}
        >
          {t("quiz.archiveBtn")}
        </button>
      }
      renderCardBody={({ deck }) => (
        <>
          <div className="muted quiz-card-desc">{resolveDeckDescription(deck, lang)}</div>
          <QuizTags tags={(deck.tags ?? []).slice(0, 4)} />
        </>
      )}
      renderCardFooter={({ deck }) => <QuizDeckCounts deck={deck} />}
      renderRowMeta={({ deck }) => (
        <>
          {t(QUIZ_KIND_LABEL_KEYS[getDeckKind(deck)])} · <QuizDeckCounts deck={deck} />
        </>
      )}
      renderItemTools={({ id }) => (
        <button
          type="button"
          className="grid-nav-icon-btn"
          title={t("quiz.home.deckSettings")}
          aria-label={t("quiz.home.deckSettings")}
          onClick={(e) => {
            e.stopPropagation();
            setSettingsDeckId(id);
          }}
          onDoubleClick={(e) => e.stopPropagation()}
        >
          <span aria-hidden="true">⚙</span>
        </button>
      )}
      renderFolderFooter={(list) => {
        const reviewing = list.reduce((sum, { deck }) => sum + (deck.review_count ?? 0), 0);
        return reviewing > 0 ? `${t("quiz.review.inReview")} ${reviewing}` : null;
      }}
    />
  );

  const blocks: SnapBlockDef[] = [
    { id: "quiz-decks", render: () => library },
    {
      id: "overview",
      render: () => (
        <QuizOverviewPanel
          decks={decks}
          folderCount={folders.length}
          selected={overviewDeck}
          onOpenDeck={openPlayer}
          onOpenSettings={setSettingsDeckId}
        />
      ),
    },
  ];

  const message = actionError || error;

  return (
    <div className="workbench-main">
      <PageHeader
        title={t("tab.quiz")}
        meta={[
          t("quiz.home.deckCount", { count: decks.length }),
          `${decks.reduce((sum, d) => sum + d.item_count, 0)} ${t("quiz.itemsUnit")}`,
        ]}
        onRefresh={() => void reload()}
        refreshDisabled={loading}
        actions={
          <>
            <button
              type="button"
              className="primary"
              onClick={() => setImportFrom("")}
            >
              {t("quiz.import.openBtn")}
              {pendingDraftCount > 0 && ` (${pendingDraftCount})`}
            </button>
            {onOpenArchive && (
              <button type="button" onClick={onOpenArchive}>
                {t("modules.tab.archived")}
              </button>
            )}
            <ModuleSettingsButton
              title={t("quiz.settings.title")}
              panel={QuizSettingsPanel}
              settings={settings}
              onUpdateSettings={onUpdateSettings}
            />
          </>
        }
        menuItems={[
          {
            id: "reset-layout",
            label: t("layout.reset"),
            onSelect: () => {
              resetSnapBoardLayout(BOARD_ID);
              setLayoutResetSignal((n) => n + 1);
            },
          },
        ]}
        banner={
          hasJobBanner(jobs) && (
            <JobBanner
              jobs={jobs}
              onCancelled={() => void reloadJobs()}
              failedAction={{
                label: t("quiz.import.openBtn"),
                onClick: () => setImportFrom("wordbook"),
              }}
            />
          )
        }
        msg={message ? `Error: ${message}` : notice}
      />

      <SnapBoard
        boardId={BOARD_ID}
        blocks={blocks}
        defaultRows={DEFAULT_ROWS}
        resetSignal={layoutResetSignal}
      />

      <QuizDeckSettingsModal
        open={settingsDeckId !== ""}
        deck={findDeck(settingsDeckId)}
        allDecks={decks}
        onClose={() => setSettingsDeckId("")}
        onSaved={() => void reload()}
      />

      {importFrom !== null && (
        <QuizImportDialog
          preferred={importFrom}
          jobs={jobs}
          onReloadJobs={reloadJobs}
          onChanged={() => notifyQuizMutated()}
          onOpen={(deckId) => {
            setImportFrom(null);
            selectDeck(deckId);
          }}
          onClose={() => setImportFrom(null)}
        />
      )}

      <ConfirmModal
        open={archiveOpen}
        title={t("quiz.archiveConfirmTitle")}
        message={t("quiz.archiveConfirmMsg")}
        detail={checkedDecks.map((d) => resolveDeckTitle(d, lang)).join("、")}
        confirmLabel={t("quiz.archiveBtn")}
        onCancel={() => setArchiveOpen(false)}
        onConfirm={() => {
          setArchiveOpen(false);
          void run(async () => {
            await quizApi.batchArchiveQuizDecks(checkedDecks.map((d) => d.id));
            notifyQuizMutated();
          });
        }}
      />
    </div>
  );
};
