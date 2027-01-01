import { req, jsonBody, hostBridge } from "../../api";
import type { JobRecord } from "../../api";
import type { TextMark } from "../../components/framework/MarkedText";
import type { DoubtDecision, TextDoubt } from "../../components/framework/TextDoubtList";

export interface QuestionCollection {
  id: string;
  title: string;
  subject: string;
  board: string;
  kind: "past_paper" | "exercise" | "other";
}

/** A subject whose papers can be cut from the user's own PDFs. */

export interface PdfSubject {
  id: string;
  title: string;
  papers: { code: string; name: string }[];
  /** The months that name its sittings: summer, autumn. */
  months: string[];
}

export interface StoredWork {
  questions: number;
  /** Numbers of the questions that were proofread, edited or decided on. */
  worked_on: string[];
  in_review: number;
  links: number;
}

/** A deleted set, or question when it has a label. */

export interface RemovedItem {
  id: string;
  deleted_at: string;
  collection_title: string;
  title: string;
  series: string;
  paper_code: string;
  question_count: number;
  question_label: string;
}

/** One in the sidebar. */

export interface StoredCollection extends QuestionCollection {
  folder_id: string;
  sort_order: number;
  updated_at: string;
  set_count: number;
}

export interface QuestionBankSettings {
  /** Empty follows the default engine of the app. */
  ocr_profile: string;
  check_model: string;
}

/** A way content comes into a module, by the id both sides know it under. */

export interface PaperCatalog {
  papers: {
    series: string;
    paper_code: string;
    paper_name: string;
    has_mark_scheme: boolean;
    /** Empty until the paper has been downloaded. */
    paper_id: string;
  }[];
}

export interface QuestionPaper {
  id: string;
  /** Id of the collection. */
  spec: string;
  collection_title: string;
  /** Empty when series and paper_code name the paper; series is empty for anything but exam papers. */
  title: string;
  series: string;
  paper_code: string;
  /** A website, or "pdf", "file", "manual", "mcp" (handed in by an AI); empty in sets older than this field. */
  source_type: string;
  /** Its PDF is kept and its layout is known. */
  can_cut_again: boolean;
  created_at: string;
  total_marks: number;
  warnings: string[];
  question_count: number;
  flagged_count: number;
  /** Questions still missing the text of the question or of its mark scheme. */
  unrecognised_count: number;
  /** Questions with a doubt that waits for the user. */
  doubtful_count: number;
  /** Transcribed questions the AI has not checked, and the model calls that would take. */
  unchecked_count: number;
  check_calls: number;
}

export interface QuestionSummary {
  id: string;
  paper_id: string;
  series: string;
  paper_code: string;
  /** The number as printed. */
  label: string;
  /** 0 when not known. */
  marks: number;
  /** Empty when there is only text. */
  image: string;
  preview: string;
  /** Start of the transcription, empty until recognised. */
  markdown: string;
  recognised: boolean;
  warnings: string[];
  reviewed: boolean;
  matched_parts: string[];
  /** Unsure and undecided doubts about the question and its mark scheme. */
  open_doubts: number;
}

export interface QuestionPart {
  id: string;
  label: string;
  text: string;
  marks: number;
}

export interface QuestionDetail {
  /** Which original PDFs are there: "paper.pdf", "ms.pdf". */
  pdfs: string[];
  id: string;
  paper_id: string;
  series: string;
  paper_code: string;
  set_title: string;
  collection_title: string;
  kind: QuestionCollection["kind"];
  /** The number as printed. */
  label: string;
  /** 0 when not known, also in the parts. */
  marks: number;
  stem: string;
  /** Transcriptions with LaTeX formulas; empty until recognised. */
  markdown: string;
  ms_markdown: string;
  image: string;
  ms_images: string[];
  warnings: string[];
  reviewed: boolean;
  parts: QuestionPart[];
  /** Only the sides the AI has checked. */
  text_check: Partial<Record<QuestionSide, SideCheck>>;
  /** Transcribing again would throw away a decision or an edit. */
  has_user_work: boolean;
  /** After saving an edit: doubts whose words are gone. */
  dropped_doubts?: number;
}

/** The question itself and its mark scheme. */

export type QuestionSide = "markdown" | "ms_markdown";

export interface SideCheck {
  doubts: TextDoubt[];
  marks: TextMark[];
  model: string;
  checked_at: string;
  /** Suggestions thrown away: not in the text, or touching pictures or tags. */
  discarded: number;
}

const PAPERS_API = "/api/modules/past_papers";

export const pastPapersApi = {
  getQuestionBankSettings: () => req<QuestionBankSettings>(`${PAPERS_API}/settings`),
  saveQuestionBankSettings: (patch: Partial<QuestionBankSettings>) =>
    req<QuestionBankSettings>(`${PAPERS_API}/settings`, jsonBody("PUT", patch)),
  dismissPaperWarnings: (paperId: string) =>
    req<{ ok: boolean }>(`${PAPERS_API}/papers/${paperId}/dismiss-warnings`, { method: "POST" }),
  listPdfSubjects: () => req<{ subjects: PdfSubject[] }>(`${PAPERS_API}/paper-pdf/subjects`),
  readPaperCover: (path: string) =>
    req<{ cover: { collection: string; series: string; paper_code: string } | null }>(
      `${PAPERS_API}/paper-pdf/cover`,
      jsonBody("POST", { path })
    ),
  importPaperPdf: (body: {
    paper_path: string;
    scheme_path: string;
    collection: string;
    series: string;
    paper_code: string;
  }) => req<{ job: JobRecord }>(`${PAPERS_API}/paper-pdf`, jsonBody("POST", body)),
  getStoredWork: (paperId: string, questionId = "") =>
    req<StoredWork>(`${PAPERS_API}/papers/${paperId}/work?question_id=${encodeURIComponent(questionId)}`),
  deletePaper: (paperId: string) =>
    req<{ removed: string }>(`${PAPERS_API}/papers/${paperId}`, { method: "DELETE" }),
  deleteQuestion: (questionId: string) =>
    req<{ removed: string }>(`${PAPERS_API}/questions/${questionId}`, { method: "DELETE" }),
  cutPaperAgain: (paperId: string) =>
    req<{ job: JobRecord }>(`${PAPERS_API}/papers/${paperId}/cut-again`, { method: "POST" }),
  listRemoved: () => req<{ removed: RemovedItem[]; keep_days: number }>(`${PAPERS_API}/removed`),
  restoreRemoved: (id: string, replace = false) =>
    req<{ paper_id: string }>(`${PAPERS_API}/removed/${id}/restore`, jsonBody("POST", { replace })),
  addManualQuestion: (body: {
    collection: string;
    set: string;
    label: string;
    marks: number | null;
    markdown: string;
    answer: string;
    assets: { name: string; content_base64: string }[];
  }) => req<{ paper_id: string; question_id: string }>(`${PAPERS_API}/manual`, jsonBody("POST", body)),
  getQuestionFileFormat: () => req<{ text: string }>(`${PAPERS_API}/question-file/format`),
  importQuestionFile: (body: { path: string } | { text: string }) =>
    req<{ set_id: string }>(`${PAPERS_API}/question-file`, jsonBody("POST", body)),
  openPaperPdf: (paperId: string, name: string) =>
    req<{ ok: boolean }>(`${PAPERS_API}/papers/${paperId}/open/${name}`, { method: "POST" }),
  listPaperSources: () => req<{ sources: QuestionCollection[] }>(`${PAPERS_API}/sources`),
  getPaperCatalog: (collection: string) =>
    req<PaperCatalog>(`${PAPERS_API}/catalog/${collection}`),
  refreshPaperCatalog: (collection: string) =>
    req<PaperCatalog>(`${PAPERS_API}/catalog/${collection}/refresh`, { method: "POST" }),
  importPapers: (collection: string, papers: { series: string; paper_code: string }[]) =>
    req<{ job: JobRecord }>(`${PAPERS_API}/papers`, jsonBody("POST", { collection, papers })),
  listQuestionCollections: () =>
    req<{ collections: StoredCollection[] }>(`${PAPERS_API}/collections`),
  recognisePaper: (paperId: string, profile_id: string, question_id = "", discard = false) =>
    req<{ job: JobRecord }>(
      `${PAPERS_API}/papers/${paperId}/recognise`,
      jsonBody("POST", { profile_id, question_id, discard })
    ),
  checkPaper: (paperId: string, profile_id: string, question_id = "", again = false) =>
    req<{ job: JobRecord }>(
      `${PAPERS_API}/papers/${paperId}/check`,
      jsonBody("POST", { profile_id, question_id, again, discard: again })
    ),
  decidePaperDoubt: (
    questionId: string,
    side: QuestionSide,
    doubtId: string,
    decision: DoubtDecision,
    custom = ""
  ) =>
    req<QuestionDetail>(
      `${PAPERS_API}/questions/${questionId}/doubts/${side}/${doubtId}`,
      jsonBody("POST", { decision, custom })
    ),
  decidePaperDoubts: (questionId: string, side: QuestionSide, ids: string[], decision: "accept" | "keep" | "") =>
    req<QuestionDetail>(
      `${PAPERS_API}/questions/${questionId}/decide-doubts/${side}`,
      jsonBody("POST", { ids, decision })
    ),
  acceptPaperDoubts: (questionId: string, side: QuestionSide) =>
    req<QuestionDetail>(`${PAPERS_API}/questions/${questionId}/accept-confident/${side}`, {
      method: "POST",
    }),
  listQuestionPapers: () =>
    req<{
      papers: QuestionPaper[];
      engines: { id: string; name: string }[];
      default_engine: string;
    }>(`${PAPERS_API}/papers`),
  listQuestions: (filter: {
    q: string;
    collection: string;
    series: string;
    paper_code: string;
    flagged: boolean;
    doubtful: boolean;
  }) =>
    req<{ questions: QuestionSummary[] }>(
      `${PAPERS_API}/questions?${new URLSearchParams({
        ...filter,
        flagged: String(filter.flagged),
        doubtful: String(filter.doubtful),
      })}`
    ),
  getQuestion: (id: string) => req<QuestionDetail>(`${PAPERS_API}/questions/${id}`),
  saveQuestion: (
    id: string,
    body: Pick<QuestionDetail, "stem" | "markdown" | "ms_markdown" | "reviewed" | "parts">
  ) => req<QuestionDetail>(`${PAPERS_API}/questions/${id}`, jsonBody("PATCH", body)),
  paperFileUrl: async (paperId: string, name: string) =>
    `${await hostBridge.getBackendUrl()}${PAPERS_API}/papers/${paperId}/files/${name}`,
};
