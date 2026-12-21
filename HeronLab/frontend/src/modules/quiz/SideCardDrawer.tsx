import React, { useEffect, useState } from "react";
import { api, type QuizPrivateCard } from "../../api";
import { hostBridge } from "../../api/hostBridge";
import { useI18n } from "../../i18n";

interface SideCardDrawerProps {
  open: boolean;
  locked: boolean;
  cardId: string;
  deckId?: string;
  onClose: () => void;
}

interface WordSense {
  pos?: string;
  meaning?: string;
  examples?: string[];
  synonyms?: string[];
  antonyms?: string[];
}

interface CountryFact {
  label?: string;
  value?: unknown;
  as_of?: string;
  source?: string;
}

function sanitizeAssetRelPath(raw: string): string {
  const parts = raw
    .replace(/\\/g, "/")
    .replace(/^\.?\//, "")
    .split("/")
    .filter((seg) => seg && seg !== ".");
  if (parts.length === 0 || parts.includes("..")) return "";
  return parts.map(encodeURIComponent).join("/");
}

export const SideCardDrawer: React.FC<SideCardDrawerProps> = ({
  open,
  locked,
  cardId,
  deckId,
  onClose,
}) => {
  const { t } = useI18n();
  const [card, setCard] = useState<QuizPrivateCard | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [flagUrl, setFlagUrl] = useState("");
  const [flagHidden, setFlagHidden] = useState(false);

  useEffect(() => {
    if (!open || locked || !cardId) {
      setCard(null);
      setErrorMsg("");
      return;
    }
    let cancelled = false;
    setLoading(true);
    setErrorMsg("");
    api
      .getQuizCard(cardId)
      .then((data) => {
        if (!cancelled) setCard(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : String(err));
          setCard(null);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, locked, cardId]);

  const senses: WordSense[] =
    card && card.card_type === "word" && Array.isArray(card.structured?.senses)
      ? (card.structured.senses as WordSense[])
      : [];

  const facts: CountryFact[] =
    card && card.card_type === "country" && Array.isArray(card.structured?.facts)
      ? (card.structured.facts as CountryFact[])
      : [];

  const isoCode =
    card && card.card_type === "country" && typeof card.structured?.iso_code === "string"
      ? card.structured.iso_code.trim()
      : "";

  const flagAssetRef =
    card && card.card_type === "country" && typeof card.structured?.flag_asset_ref === "string"
      ? card.structured.flag_asset_ref.trim()
      : "";

  useEffect(() => {
    setFlagHidden(false);
    if (!flagAssetRef) {
      setFlagUrl("");
      return;
    }
    let cancelled = false;
    hostBridge
      .getBackendUrl()
      .then((base) => {
        if (cancelled) return;
        if (flagAssetRef.startsWith("shared:")) {
          const encoded = sanitizeAssetRelPath(flagAssetRef.slice("shared:".length));
          setFlagUrl(encoded ? `${base}/api/modules/quiz/shared-assets/${encoded}` : "");
          return;
        }
        if (/^(https?:\/\/|data:image\/)/i.test(flagAssetRef)) {
          setFlagUrl(flagAssetRef);
          return;
        }
        const encoded = sanitizeAssetRelPath(flagAssetRef);
        if (!encoded) {
          setFlagUrl("");
          return;
        }
        if (deckId) {
          setFlagUrl(`${base}/api/modules/quiz/decks/${encodeURIComponent(deckId)}/assets/${encoded}`);
        } else {
          setFlagUrl(`${base}/api/modules/quiz/shared-assets/${encoded}`);
        }
      })
      .catch(() => {
        if (!cancelled) setFlagUrl("");
      });
    return () => {
      cancelled = true;
    };
  }, [flagAssetRef, deckId]);

  if (!open) return null;

  return (
    <aside className="quiz-side-card-drawer">
      <div className="quiz-side-card-header">
        <strong>{t("quiz.card.drawerTitle")}</strong>
        <button type="button" className="quiz-compact-btn" onClick={onClose}>
          {t("common.close")}
        </button>
      </div>

      <div className="quiz-side-card-body">
        {locked ? (
          <div className="quiz-card-spoiler-lock">
            <div style={{ fontWeight: 600, marginBottom: 6 }}>{t("quiz.card.lockedTitle")}</div>
            <div className="muted" style={{ fontSize: 13 }}>
              {t("quiz.card.lockedHint")}
            </div>
          </div>
        ) : !cardId ? (
          <div className="muted" style={{ fontSize: 13 }}>
            {t("quiz.card.noCard")}
          </div>
        ) : loading ? (
          <div className="muted" style={{ fontSize: 13 }}>
            {t("common.loading")}
          </div>
        ) : errorMsg ? (
          <div className="status-inline status-inline--error">{errorMsg}</div>
        ) : !card ? null : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div>
              <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                {flagUrl && !flagHidden && (
                  <img
                    src={flagUrl}
                    alt={`${card.canonical_name} flag`}
                    onError={() => setFlagHidden(true)}
                    style={{
                      height: 22,
                      width: "auto",
                      maxWidth: 40,
                      objectFit: "contain",
                      borderRadius: 2,
                      border: "1px solid var(--border, rgba(148, 163, 184, 0.35))",
                      background: "var(--bg-subtle, transparent)",
                      display: "block",
                    }}
                  />
                )}
                <h4 style={{ margin: 0 }}>{card.canonical_name}</h4>
                <span className="badge">{card.card_type}</span>
                {isoCode && (
                  <span className="badge">
                    {t("quiz.card.isoCode")}: {isoCode}
                  </span>
                )}
              </div>
              {card.disambiguation_hint && (
                <div className="muted" style={{ fontSize: 12.5, marginTop: 4 }}>
                  {card.disambiguation_hint}
                </div>
              )}
              {card.aliases.length > 0 && (
                <div className="row" style={{ gap: 6, flexWrap: "wrap", marginTop: 8 }}>
                  {card.aliases.map((a) => (
                    <span key={a.alias_norm} className="quiz-tag-chip">
                      {a.alias_raw}
                    </span>
                  ))}
                </div>
              )}
            </div>

            {senses.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {senses.map((sense, idx) => (
                  <div key={idx} className="quiz-card-sense-block">
                    <div style={{ fontWeight: 600, fontSize: 13.5 }}>
                      {sense.pos ? <span className="muted" style={{ marginRight: 6 }}>{sense.pos}</span> : null}
                      {sense.meaning}
                    </div>
                    {sense.examples && sense.examples.length > 0 && (
                      <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 12.5 }}>
                        {sense.examples.map((ex, i) => (
                          <li key={i} className="muted">
                            {ex}
                          </li>
                        ))}
                      </ul>
                    )}
                    {sense.synonyms && sense.synonyms.length > 0 && (
                      <div style={{ fontSize: 12, marginTop: 6 }}>
                        <span className="muted">{t("quiz.card.synonyms")}: </span>
                        {sense.synonyms.join(", ")}
                      </div>
                    )}
                    {sense.antonyms && sense.antonyms.length > 0 && (
                      <div style={{ fontSize: 12, marginTop: 2 }}>
                        <span className="muted">{t("quiz.card.antonyms")}: </span>
                        {sense.antonyms.join(", ")}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {card.card_type === "country" && (
              <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13 }}>
                {(Boolean(card.structured?.iso2) || Boolean(card.structured?.iso3)) && (
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    {Boolean(card.structured?.iso2) && (
                      <span className="badge">ISO2: {String(card.structured.iso2)}</span>
                    )}
                    {Boolean(card.structured?.iso3) && (
                      <span className="badge">ISO3: {String(card.structured.iso3)}</span>
                    )}
                  </div>
                )}
                {facts.length > 0 && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <div className="muted" style={{ fontSize: 12, fontWeight: 600 }}>
                      {t("quiz.card.facts")}
                    </div>
                    {facts.map((fact, idx) => (
                      <div key={idx} className="quiz-card-sense-block">
                        <div>
                          <strong>{fact.label}: </strong>
                          {String(fact.value ?? "")}
                        </div>
                        {(fact.as_of || fact.source) && (
                          <div
                            className="row"
                            style={{ gap: 6, alignItems: "center", flexWrap: "wrap", marginTop: 4 }}
                          >
                            {fact.as_of && (
                              <span className="badge" style={{ fontSize: 11 }}>
                                {t("quiz.card.asOf")} {fact.as_of}
                              </span>
                            )}
                            {fact.source && (
                              <span className="muted" style={{ fontSize: 11.5 }}>
                                {t("quiz.card.source")}: {fact.source}
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {card.body_md && (
              <div className="quiz-card-body-md">
                {card.body_md}
              </div>
            )}
          </div>
        )}
      </div>
    </aside>
  );
};
