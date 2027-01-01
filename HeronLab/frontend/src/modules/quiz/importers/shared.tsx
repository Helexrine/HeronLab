import React from "react";
import { RequestError } from "../../../api";
import {
  quizApi,
  type QuizImporterDraftResult,
  type QuizIngestionResult,
  type QuizValidationIssue,
} from "../api";
import { CustomSelect } from "../../../components/CustomSelect";
import { useI18n } from "../../../i18n";

/** What a source does with its result. */
export interface ImportResultHandlers {
  /** A draft was made; ``clean`` when there is nothing in it the user has to look at. */
  onDraft: (draftId: string, clean: boolean) => void;
  /** A deck was written directly, without a draft. */
  onImported: (deckId: string, title: string) => void;
}

export type ConflictPolicy = "reject" | "create_new" | "new_version";

export function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export function isCleanDraft(result: QuizImporterDraftResult): boolean {
  return !result.warnings?.length && !result.missing_pictures;
}

export function parseTags(raw: string): string[] {
  return [...new Set(raw.split(/[,，]/).map((tag) => tag.trim()).filter(Boolean))];
}

type Translate = ReturnType<typeof useI18n>["t"];

/** The deck a conflict is with, by the name the user knows it by. */
export function existingTitle(err: RequestError): string {
  return String(err.detail.existing_title || "");
}

/** Makes a deck of a draft; that the deck is there already is said in the user's words. */
export async function commitDraft(
  draftId: string,
  policy: ConflictPolicy,
  t: Translate
): Promise<QuizIngestionResult> {
  try {
    return await quizApi.commitQuizDraft(draftId, policy);
  } catch (err) {
    if (err instanceof RequestError && err.code === "DECK_CONFLICT") {
      throw new Error(t("quiz.import.deckExists", { title: existingTitle(err) }));
    }
    throw err;
  }
}

export function parseJsonObject(
  raw: string,
  t: Translate
): Record<string, unknown> {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch (err) {
    throw new Error(`${t("quiz.import.invalidJson")}: ${errorText(err)}`);
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error(t("quiz.import.invalidJsonObject"));
  }
  return parsed as Record<string, unknown>;
}

/** What to do when a deck of the same name or origin is already there. */
export const PolicySelect: React.FC<{
  value: ConflictPolicy;
  onChange: (policy: ConflictPolicy) => void;
}> = ({ value, onChange }) => {
  const { t } = useI18n();
  return (
    <>
      <span className="muted">{t("quiz.import.conflictPolicy")}</span>
      <CustomSelect
        className="quiz-policy-select"
        value={value}
        onChange={(next) => onChange(next as ConflictPolicy)}
        ariaLabel={t("quiz.import.conflictPolicy")}
        options={[
          { value: "reject", label: t("quiz.import.policyReject") },
          { value: "create_new", label: t("quiz.import.policyCreateNew") },
          { value: "new_version", label: t("quiz.import.policyNewVersion") },
        ]}
      />
    </>
  );
};

export const IssueList: React.FC<{ issues: QuizValidationIssue[] }> = ({ issues }) => (
  <ul className="quiz-issue-list">
    {issues.map((issue, index) => (
      <li key={index}>
        {issue.path && <code>{issue.path}</code>}
        {issue.path && ": "}
        {issue.message}
      </li>
    ))}
  </ul>
);
