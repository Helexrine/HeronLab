import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  quizApi,
  type QuizAnswerCheckResult,
  type QuizDeckSummary,
  type QuizDimensionSpec,
  type QuizItemRecord,
} from "./api";
import { useI18n } from "../../i18n";
import type { ReviewFaceProps } from "../../moduleRegistry";
import { QuizAssetViewer } from "./components/QuizAssetViewer";
import { SvgMapPlayer } from "./plugins/SvgMapPlayer";
import { SideCardDrawer } from "./SideCardDrawer";
import { pickDimension, resolveDimensionAnswer } from "./utils/quizDimensions";
import {
  resolveDimensionLabel,
  resolveItemExplanation,
  resolveItemPrompt,
  resolveItemPromptSub,
} from "./utils/quizI18n";
import "./quiz.css";
import "./quizHub.css";
import "./quizPlayer.css";

interface Loaded {
  item: QuizItemRecord;
  deck: QuizDeckSummary;
  dimensions: QuizDimensionSpec[];
  /** Every item of a map deck, which the map needs to draw its regions. */
  mapItems: QuizItemRecord[] | null;
}

/** A quiz question under review: type the answer, or just turn it over. */
export const QuizReviewFace: React.FC<ReviewFaceProps> = ({
  itemId,
  revealed,
  onReveal,
  onSuggest,
  layout,
}) => {
  const { lang, t } = useI18n();
  const [data, setData] = useState<Loaded | null>(null);
  const [input, setInput] = useState("");
  const [result, setResult] = useState<QuizAnswerCheckResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const [cardOpen, setCardOpen] = useState(false);
  const [zoomed, setZoomed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const res = await quizApi.getQuizItem(itemId);
        const mapItems =
          res.deck.question_type === "svg_map_click"
            ? (await quizApi.listQuizDeckItems(res.deck.id)).items
            : null;
        if (!cancelled) setData({ ...res, mapItems });
      } catch (err: unknown) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [itemId]);

  const dimension = data ? pickDimension(data.deck.id, data.dimensions, lang) : "";
  const spec = data?.dimensions.find((d) => d.key === dimension);
  const answer = data ? resolveDimensionAnswer(data.item, dimension) : null;
  const prompt = data ? resolveItemPrompt(data.item, lang) : "…";
  const promptSub = data ? resolveItemPromptSub(data.item, lang) : "";
  const explanation = data ? resolveItemExplanation(data.item, lang) : "";
  const isVisual = Boolean(
    data && (data.item.asset_ref || data.item.payload?.chem || data.item.payload?.smiles)
  );

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (revealed || checking || !data) return;
    const typed = input.trim();
    if (!typed) {
      onReveal();
      return;
    }
    setChecking(true);
    try {
      const res = await quizApi.checkQuizAnswer(data.deck.id, itemId, typed, dimension || undefined);
      setResult(res);
      onSuggest(res.correct ? 3 : 1);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setChecking(false);
      onReveal();
    }
  };

  const form = (
    <form className="quiz-review-form" onSubmit={(e) => void submit(e)}>
      <input
        type="text"
        value={input}
        // A card shows one question, so typing can start right away.
        autoFocus={layout === "card"}
        autoComplete="off"
        disabled={revealed || checking}
        aria-label={prompt}
        placeholder={t("quiz.review.placeholder")}
        onChange={(e) => setInput(e.target.value)}
      />
    </form>
  );

  const verdict = revealed && answer && (
    <div className="quiz-review-answer">
      {result && (
        <span className={`quiz-review-badge${result.correct ? " is-correct" : " is-wrong"}`}>
          {t(result.correct ? "quiz.review.correct" : "quiz.review.wrong")}
        </span>
      )}
      <strong>{result?.expected_canonical || answer.canonical}</strong>
      {answer.aliases.length > 0 && <span className="muted">（{answer.aliases.join(", ")}）</span>}
      {explanation && <div className="quiz-review-note">{explanation}</div>}
    </div>
  );

  const errorLine = error && <div className="status-inline status-inline--error">{error}</div>;

  if (layout === "tile") {
    const picture = data && (
      <QuizAssetViewer
        assetRef={data.item.asset_ref}
        payload={data.item.payload}
        deckId={data.deck.id}
        alt={prompt}
        hideErrorRef
      />
    );
    return (
      <div className="quiz-review-tile">
        <button
          type="button"
          className="quiz-review-tile-image"
          title={t("quiz.review.enlarge")}
          aria-label={t("quiz.review.enlarge")}
          onClick={() => setZoomed(true)}
        >
          {picture}
        </button>
        <div className="quiz-review-tile-prompt">{prompt}</div>
        {spec && data && (
          <div className="muted">{resolveDimensionLabel(spec, data.deck.meta, lang)}</div>
        )}
        {form}
        {verdict}
        {errorLine}
        {zoomed &&
          createPortal(
            <button
              type="button"
              autoFocus
              className="quiz-review-zoom"
              aria-label={t("common.close")}
              onClick={() => setZoomed(false)}
              onKeyDown={(e) => e.key === "Escape" && setZoomed(false)}
            >
              {picture}
            </button>,
            document.body
          )}
      </div>
    );
  }

  if (layout === "row") {
    return (
      <div className="quiz-review-row">
        <div className="quiz-review-row-prompt">
          {isVisual && data && (
            <div className="quiz-thumb">
              <QuizAssetViewer
                assetRef={data.item.asset_ref}
                payload={data.item.payload}
                deckId={data.deck.id}
                alt={prompt}
                compact
                hideErrorRef
              />
            </div>
          )}
          <div>
            <strong>{prompt}</strong>
            {promptSub && <div className="muted">{promptSub}</div>}
          </div>
        </div>
        <div>
          {form}
          {verdict}
          {errorLine}
        </div>
      </div>
    );
  }

  return (
    <div className="quiz-review-card">
      <h2 className="quiz-review-prompt">{prompt}</h2>
      {promptSub && <div className="muted">{promptSub}</div>}
      {spec && data && (
        <div className="muted">
          {t("quiz.player.dimensionLabel")}: {resolveDimensionLabel(spec, data.deck.meta, lang)}
        </div>
      )}
      {data?.mapItems ? (
        <SvgMapPlayer
          deck={data.deck}
          mode="review"
          items={data.mapItems}
          highlightItemId={itemId}
        />
      ) : (
        isVisual &&
        data && (
          <div className="quiz-review-asset">
            <QuizAssetViewer
              assetRef={data.item.asset_ref}
              payload={data.item.payload}
              deckId={data.deck.id}
              alt={prompt}
            />
          </div>
        )
      )}
      <div className="quiz-review-middle">
        {form}
        {verdict}
        {errorLine}
        {revealed && data?.item.card_id && !cardOpen && (
          <button type="button" className="btn-compact" onClick={() => setCardOpen(true)}>
            {t("quiz.card.viewCard")}
          </button>
        )}
      </div>
      {revealed && data && cardOpen && (
        <SideCardDrawer
          open
          locked={false}
          cardId={data.item.card_id}
          deckId={data.deck.id}
          onClose={() => setCardOpen(false)}
        />
      )}
    </div>
  );
};
