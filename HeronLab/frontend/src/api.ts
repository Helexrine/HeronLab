// Typed API client for Heron backend.

import type { TextMark } from "./components/framework/MarkedText";
import type { DoubtDecision, TextDoubt } from "./components/framework/TextDoubtList";
export interface StorageSettings {
  data_root: string;
  obsidian_vault_path: string;
  obsidian_vault_exists: boolean;
}

/** How hard a model thinks before it answers. */
export type ReasoningEffort = "none" | "low" | "medium" | "high" | "xhigh" | "max";

export interface LLMProfile {
  id: string;
  name: string;
  base_url: string;
  model: string;
  max_concurrency: number;
  agent_max_steps?: number | null;
  /** Empty leaves the choice to the model. */
  reasoning_effort: ReasoningEffort | "";
  /** Levels the model accepts; empty when they are unknown. */
  efforts: ReasoningEffort[];
  supports_vision: boolean;
  api_key_masked?: string;
}

export interface KnowledgeCard {
  id: string;
  title: string;
  aliases: string[];
  has_body: boolean;
  is_sample: boolean;
  /** Null when the card was never added to review. */
  review: "active" | "paused" | null;
  /** `child` lists cards one level below this one, `related` cards without a level. */
  branches: { id: string; title: string; kind: "child" | "related"; card_ids: string[] }[];
}

/** Offset of a dragged node from the node it hangs on, and on which side of it. */
export type KnowledgePin = readonly [dx: number, dy: number, side: "right" | "left" | "down" | "up"];

export interface KnowledgeGraph {
  cards: KnowledgeCard[];
  /** Dragged nodes: centre card, then path of the node, then its offset. */
  positions: Record<string, Record<string, KnowledgePin>>;
}

export interface KnowledgePlacement {
  owner_id: string;
  /** An existing card, or a title that names an existing or a new one. */
  card_id?: string;
  title?: string;
  /** An existing branch, or a title for a new one. */
  branch_id?: string;
  branch_title?: string;
  kind?: "child" | "related";
  /** Moves the card out of this branch. */
  from_branch_id?: string;
}

export interface KnowledgeTextHit {
  card_id: string;
  before: string;
  match: string;
  after: string;
  count: number;
}

/** What question sets belong to: one subject of an exam board, a workbook, a topic. */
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
export interface ImportSourceState {
  id: string;
  enabled: boolean;
  count: number;
  /** Empty when nothing has come in through it. */
  last_used: string;
}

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

export interface VideoInfo {
  key: string;
  platform: "bilibili" | "youtube" | "local";
  title: string;
  url: string;
  local_path: string;
  author: string;
  duration: number;
  published: string;
  subtitle_lang: string;
}

export interface VideoWorkspace {
  id: string;
  title: string;
  /** created: nothing done yet; transcribed: no notes yet; done: has notes. */
  status: "created" | "transcribed" | "done";
  meta: { video: VideoInfo };
  folder_id: string;
  sort_order: number;
  updated_at: string;
}

export interface VideoTranscript {
  source: "manual" | "auto" | "asr";
  language: string;
  model: string;
  device: string;
  warnings: string[] | null;
  paragraphs: { id: string; start: number; end: number; text: string }[];
}

export interface VideoNotesVersion {
  version: number;
  created_at: string;
  model: string;
  feedback: string;
  /** Made from an earlier transcript. */
  outdated: boolean;
}

export interface VideoWorkspaceDetail extends VideoWorkspace {
  transcript: VideoTranscript | null;
  notes: Record<string, { active: number; versions: VideoNotesVersion[] }>;
  notes_error: string;
}

export interface VideoNotesBlock {
  id: string;
  start: number;
  end: number;
  /** As it reads with the present decisions; `marks` are the doubts in it. */
  text: string;
  marks: TextMark[];
}

export interface VideoDoubt extends TextDoubt {
  start: number;
  places: { block: string; start: number }[];
}

export interface VideoNotes {
  template: string;
  template_name: string;
  version: number;
  created_at: string;
  model: string;
  language: string;
  warnings: string[];
  summary?: {
    thesis: string;
    points: { section: string; title: string; text: string }[];
    quotes: { section: string; text: string }[];
  };
  sections: {
    id: string;
    title: string;
    digest?: string;
    start: number;
    end: number;
    blocks: VideoNotesBlock[];
  }[];
  dropped: { start: number; kind: "sponsor" | "other"; reason: string; facts: string }[];
  doubts: VideoDoubt[];
  markdown: string;
  markdown_path: string;
}

/** Empty folders, model and device follow the speech runtime's config file, or else the default. */
export interface SpeechSettings {
  engine: "whisper" | "api";
  api_base_url: string;
  api_model: string;
  root: string;
  model_dir: string;
  model: string;
  device: string;
  language: string;
}

/** The saved choices, and what is really used on this computer. */
export interface SpeechStatus {
  settings: SpeechSettings;
  has_api_key: boolean;
  /** The online service that gets the audio; empty when it stays on this computer. */
  upload_host: string;
  root: string;
  model_dir: string;
  model: string;
  /** "cuda", "cpu" or the host name of the service. */
  device: string;
  models: string[];
  parts: Record<string, boolean>;
  ready: boolean;
}

export interface SpeechCheck {
  ok: boolean;
  /** Empty when there is no usable GPU. */
  gpu: string;
  error: string;
}

export interface VideoNotesSettings {
  settings: {
    online_profile_id: string;
    local_profile_id: string;
    instructions: Record<string, string>;
  };
  templates: { id: string; name: string; instructions: string; builtin_instructions: string }[];
  speech: SpeechStatus;
  /** Which of the external programs were found. */
  tools: Record<string, boolean>;
  default_profiles: { online: string; local: string };
  local_profile_ids: string[];
}

export interface VideoRunRequest {
  template: string;
  profile_id: string;
  feedback: string;
  language: string;
  use_subtitles: boolean;
  force_transcribe: boolean;
  /** Send the sound of a local video to an online speech service. */
  allow_upload: boolean;
}

export type OCRProviderType = "mineru_local" | "vlm_api" | "custom_http" | "local_cli" | "paddle_vl";

export interface OCRProfile {
  id: string;
  name: string;
  provider_type: OCRProviderType;
  config: Record<string, any>;
  is_default: boolean;
  api_key_masked?: string;
}

export interface OCRServiceStatus {
  online: boolean;
  base_url: string;
  managed: boolean;
  pid: number | null;
  error?: string;
  recent_output: string[];
}

export interface ChapterVersionActivateResult {
  chapter_no: string;
  active_version: number;
  source_version: string;
  kp_count: number;
  stale_mappings_count: number;
  info: Record<string, any>;
}

export interface WorkspaceReferenceItem {
  target_type: string;
  target_scope_id: string;
  target_title: string;
  target_subject: string;
  total_mappings: number;
  distinct_targets: number;
  chapters: string[];
  status_counts: {
    suggested: number;
    confirmed: number;
    stale: number;
    rejected: number;
  };
  match_level_counts: {
    coarse: number;
    refined: number;
    direct: number;
  };
  stale_count: number;
  latest_updated_at: string;
}

export interface WorkspaceReferencesSummary {
  source_workspace_id: string;
  total_mappings: number;
  stale_count: number;
  reference_count: number;
  references: WorkspaceReferenceItem[];
}

export interface SyllabusBookRef {
  id: string;
  title: string;
  slug: string;
}

export interface SyllabusPageRange {
  start_pdf_page: number;
  end_pdf_page: number;
  role: "content" | "glossary" | "reference";
}

export interface SyllabusPart {
  id: string;
  syllabus_id?: string;
  part_code: string;
  title: string;
  paper_codes: string[];
  requirement: "compulsory" | "optional" | "shared_meta";
  option_group: string;
  requires_part_ids: string[];
  page_ranges: SyllabusPageRange[];
  sort_order?: number;
  extract_status?: "pending" | "running" | "done" | "failed" | string;
  extract_warnings?: string[];
  preview_text?: string;
}

export interface SyllabusRouteRules {
  min_optional?: number;
  max_recommended_optional?: number | null;
  recommended_optional?: number | null;
  max_optional?: number | null;
  allow_extra_optional?: boolean;
  allow_extra?: boolean;
  [key: string]: unknown;
}

export interface SyllabusRouteValidationWarning {
  code: string;
  severity: "warning" | "info" | string;
  message: string;
  part_id?: string;
  part_code?: string;
  requires_part_id?: string;
  requires_part_code?: string;
  optional_count?: number;
  min_optional?: number;
  max_recommended_optional?: number;
  allow_extra_optional?: boolean;
}

export interface SyllabusRouteValidation {
  valid: boolean;
  warnings: SyllabusRouteValidationWarning[];
  selected_part_ids: string[];
  missing_compulsory: string[];
  missing_prerequisites: Array<{
    part_id: string;
    part_code: string;
    requires_part_id: string;
    requires_part_code: string;
  }>;
  optional_count: number;
  is_over_selected: boolean;
  allow_extra_optional: boolean;
}

export interface SyllabusRoute {
  id: string;
  syllabus_id?: string;
  name: string;
  part_ids: string[];
  is_active: boolean;
  validation?: SyllabusRouteValidation;
}

export interface SyllabusMeta {
  exam_board: string;
  spec_code: string;
  spec_version: string;
  route_rules: SyllabusRouteRules;
  schema_version: number;
}

export interface SyllabusAnalyzePartsResponse {
  syllabus_id: string;
  meta: SyllabusMeta;
  parts: SyllabusPart[];
  routes: SyllabusRoute[];
  excluded_sections: Array<Record<string, unknown> | string>;
  warnings: string[];
}

export interface SyllabusPartsResponse {
  syllabus_id: string;
  meta: SyllabusMeta;
  parts: SyllabusPart[];
}

export interface SyllabusPagePreview {
  pdf_page: number;
  exists: boolean;
  text: string;
}

export interface SyllabusPointReferenceWorkspace {
  workspace_id: string;
  title: string;
  mapping_chapter_count: number;
  kp_link_count: number;
  chapter_titles: string[];
}

export interface SyllabusPointReferences {
  syllabus_id: string;
  point_id: string;
  part_id: string;
  part_code: string;
  code: string;
  title: string;
  total_references: number;
  workspaces: SyllabusPointReferenceWorkspace[];
}

export interface SyllabusPointDeleteResult {
  deleted: boolean;
  mode: string;
  point_id: string;
  target_point_id: string;
  affected_workspaces: number;
  updated_links: number;
}

export interface SyllabusPoint {
  point_id?: string;
  part_id?: string;
  part_code?: string;
  topic_code?: string;
  topic_title?: string;
  code: string;
  parent_code?: string;
  title: string;
  description?: string;
  guidance?: string;
  pdf_pages?: number[];
}

export interface SyllabusSection {
  section_no: string;
  title: string;
  start_page: number;
  end_page: number;
  is_exam_content: boolean;
  reason?: string;
  section_md_rel?: string;
  page_count?: number;
  char_count?: number;
}

export interface SyllabusSummary {
  id: string;
  title: string;
  subject: string;
  source_file: string;
  status: "pending" | "ocr_done" | "sliced" | "done" | "ready" | "failed";
  point_count: number;
  books: SyllabusBookRef[];
  folder_id?: string;
  sort_order?: number;
  updated_at: string;
  schema_version?: number;
  exam_board?: string;
  spec_code?: string;
  spec_version?: string;
}

export interface SyllabusDetail extends SyllabusSummary {
  points: SyllabusPoint[];
  schema_version?: number;
  exam_board?: string;
  spec_code?: string;
  spec_version?: string;
  route_rules?: SyllabusRouteRules;
  parts?: SyllabusPart[];
  routes?: SyllabusRoute[];
  active_route?: SyllabusRoute | null;
  active_route_id?: string;
  route_validation?: SyllabusRouteValidation | null;
  has_raw_md?: boolean;
  has_toc_md?: boolean;
  has_points_md?: boolean;
  toc?: SyllabusSection[];
}

export type MappingStatus = "suggested" | "confirmed" | "stale" | "rejected";
export type MappingRole = "primary" | "secondary" | "example" | "prerequisite";
export type MappingMatchLevel = "coarse" | "refined" | "direct";

export interface MappingStatusCounts {
  suggested: number;
  confirmed: number;
  stale: number;
  rejected: number;
}

export interface MaterialItemDetail {
  module: string;
  version: string;
  page: number;
  chapter_no: string;
  title: string;
  container_title: string;
  sections: { key: "core" | "derivation" | "formulas" | "pitfalls"; markdown: string }[];
}

export interface CoverageHit {
  mapping_id?: string;
  workspace_id: string;
  book_title: string;
  slug: string;
  chapter_no?: string;
  source_type?: string;
  source_id?: string;
  source_version?: string;
  match_level?: MappingMatchLevel;
  level: "refined" | "coarse" | "direct";
  role?: MappingRole;
  status?: MappingStatus;
  evidence?: Record<string, any>;
  chapters: string[];
  kp_count: number;
}

export interface SyllabusCoveragePoint extends SyllabusPoint {
  status: "refined" | "coarse" | "uncovered";
  covered_by: CoverageHit[];
  books_evidence?: CoverageHit[];
  stale_count?: number;
  status_counts?: MappingStatusCounts;
}

export interface SyllabusCoveragePart {
  id: string;
  part_code: string;
  title: string;
  paper_codes: string[];
  requirement: string;
  option_group: string;
  extract_status: string;
  total: number;
  covered: number;
  refined: number;
  coarse: number;
  uncovered: number;
  stale_count?: number;
  status_counts?: MappingStatusCounts;
  points: SyllabusCoveragePoint[];
}

export interface SyllabusCoverage {
  syllabus_id: string;
  books: SyllabusBookRef[];
  total: number;
  covered: number;
  refined: number;
  coarse?: number;
  uncovered: number;
  stale_count?: number;
  status_counts?: MappingStatusCounts;
  route_id?: string;
  route_name?: string;
  route_validation?: SyllabusRouteValidation | null;
  parts?: SyllabusCoveragePart[];
  points: SyllabusCoveragePoint[];
}

export interface SyllabusReviewTarget {
  id: string;
  title: string;
  parent: string;
  /** The part and topic it is under. */
  group: string;
}

export interface SyllabusReview {
  id: string;
  syllabus_id: string;
  everything: boolean;
  books: string[];
  targets: SyllabusReviewTarget[];
  items: RunItem[];
  assignments: Record<string, ItemHome>;
  /** How much of what waits is certain enough to be confirmed by the rule. */
  by_rule: number;
  /** After approving: the items left out because their material is gone. */
  skipped?: number;
}

export interface SyllabusMappingSummary {
  total: number;
  pending: number;
  stale: number;
  units: (MaterialUnitRef & {
    mapped: number;
    pending: number;
    stale: number;
    /** A model has been asked about it, for the route given. */
    asked: boolean;
  })[];
}

export interface SyllabusMappingItem {
  id: string;
  source_type: string;
  source_workspace_id: string;
  source_id: string;
  source_version: string;
  source_chapter_no: string;
  target_type: string;
  target_scope_id: string;
  target_id: string;
  match_level: MappingMatchLevel;
  role: MappingRole;
  status: MappingStatus;
  evidence: Record<string, any>;
  created_at: string;
  updated_at: string;
  book_title?: string;
  part_code?: string;
  point_code?: string;
  point_title?: string;
}

export interface SyllabusMappingListResponse {
  syllabus_id: string;
  total: number;
  stale_count: number;
  items: SyllabusMappingItem[];
}

export interface SyllabusPublishOutlineResult {
  syllabus_id: string;
  output_path: string;
  manifest_path: string;
  manifest: Record<string, any>;
  stats: {
    total_points: number;
    covered_points: number;
    refined_points: number;
    coarse_points: number;
    uncovered_points: number;
    mapping_count: number;
    route_id: string;
    route_name: string;
  };
  publish: {
    published?: number;
    skipped?: number;
    warnings?: string[];
    vault_path?: string;
    [key: string]: any;
  };
}

export interface SyllabusToolSettings {
  default_ocr_profile_id: string;
  extract_profile_id: string;
  mapping_profile_id: string;
  /** Whether certain mappings are confirmed without the user. */
  auto_confirm: "on" | "off";
}

export interface TextbookToolSettings {
  ocr_provider: "mineru_local" | "vlm_api" | "manual_import";
  default_ocr_profile_id: string;
  mineru_exe: string;
  mineru_host: string;
  mineru_port: number;
  mineru_tier: string;
  mineru_ocr_mode: string;
  vlm_profile_id: string;
  vlm_dpi: number;
  toc_profile_id: string;
  chapter_profile_id: string;
  chapter_concurrency: number;
  mapping_profile_id: string;
  default_preset_id: string;
  item_profile_id: string;
  item_prompt: string;
}

export interface ExtractionPreset {
  id: string;
  name: string;
  description: string;
  require_glossary: boolean;
  require_derivation: boolean;
  require_formula_examples: boolean;
  system_prompt: string;
  extra_instructions: string;
}

export interface ReasoningTrace {
  id: string;
  model: string;
  profile_name: string;
  label: string;
  module_type?: string;
  workspace_id?: string;
  status: "thinking" | "answering" | "done" | "failed";
  reasoning: string;
  content_preview: string;
  started_at: string;
  updated_at: string;
  finished_at: string | null;
  error?: string;
}

export interface StorageMigrationResult {
  migrated: boolean;
  old_path: string;
  new_path: string;
  warnings: string[];
  storage: StorageSettings;
}

export interface FolderItem {
  id: string;
  module_type: string;
  name: string;
  sort_order: number;
  collapsed: boolean;
  created_at: string;
  updated_at: string;
}

export interface ModuleAttentionStatus {
  module_id: string;
  count: number;
  remind: boolean;
  /** For a count made of other modules' items: how many belong to each. */
  parts?: Record<string, number>;
}

/** How spaced repetition stands for one item; only the fields pages use. */
export interface ReviewState {
  status: "active" | "paused";
  reps: number;
  due_at: string;
}

export interface ReviewSettings {
  new_per_day: number;
  review_per_day: number;
  day_start_hour: number;
  retention_percent: number;
  maximum_interval: number;
  reminder_enabled: boolean;
  mix: boolean;
  show_suggested_scoring: boolean;
  suggest_on_correct: "good" | "hard";
  suggest_on_wrong: "again" | "hard";
  disabled_sources: string[];
}

export type ReviewMode = "recall" | "answer";

export interface ReviewOverview {
  total: number;
  groups: Array<{
    module_id: string;
    group_id: string;
    title: string;
    mode: ReviewMode;
    titles: string[];
    details: string[];
    due: number;
    new: number;
  }>;
  old: { done: number; total: number };
  new: { done: number; total: number; limit: number };
  forecast: Array<{ date: string; count: number }>;
  sources: Array<{
    module_id: string;
    mode: ReviewMode;
    items: number;
    groups: number;
    enabled: boolean;
  }>;
}

export interface ReviewQueueItem {
  module_id: string;
  item_id: string;
  mode: ReviewMode;
  title: string;
  group_id: string;
  group_title: string;
  detail: string;
  /** The module's review face can show this item as a row of a list. */
  listable: boolean;
  /** A list shows it in the image grid of its group. */
  tile: boolean;
  reps: number;
  /** Seconds until the item would come back, by rating "1" | "2" | "3". */
  intervals: Record<string, number>;
}

export interface ReviewItemRow {
  module_id: string;
  item_id: string;
  title: string;
  group_id: string;
  group_title: string;
  status: "active" | "paused";
  due_at: string | null;
  /** Review days from today, below zero when overdue; null for a new item. */
  due_in: number | null;
  reps: number;
  lapses: number;
}

export type ReviewBatchAction = "pause" | "resume" | "remove" | "due_today";

export interface ReviewQueue {
  items: ReviewQueueItem[];
  done: number;
}

export interface FolderReorderPayload {
  module_type: string;
  folder_orders: Array<{ id: string; sort_order: number }>;
  item_orders: Array<{ id: string; folder_id: string; sort_order: number }>;
}

export type AgentCommandPolicy = "ask" | "auto" | "disabled";

export interface AgentSettings {
  agent_max_steps: number;
}

export type AgentRunStatus = "running" | "waiting_approval" | "done" | "error" | "cancelled";

export interface AgentPendingApproval {
  approval_id: string;
  tool_name: string;
  title?: string;
  summary?: string;
  details?: Record<string, unknown>;
  command?: string;
  cwd?: string;
  message_id?: string;
  tool_call?: ChatToolCall | null;
}

export interface AgentActiveRun {
  run_id: string;
  session_id: string;
  module_type: string;
  workspace_id: string;
  workspace_title: string;
  session_title: string;
  status: AgentRunStatus;
  started_at: string;
  finished_at: string | null;
  last_seq: number;
  step_limit_reached?: boolean;
  error?: string;
  pending_approval?: AgentPendingApproval | null;
}

export interface ChatSession {
  id: string;
  module_type: string;
  workspace_id: string;
  title: string;
  model_profile_id: string;
  archived: boolean;
  kind: "chat" | "pipeline_trace";
  engine_id: string;
  engine_model: string;
  /** Empty follows the settings. */
  reasoning_effort: ReasoningEffort | "";
  created_at: string;
  updated_at: string;
}

export interface ChatEngineStatus {
  id: string;
  name: string;
  state: "checking" | "ready" | "not_installed" | "outdated" | "signed_out" | "error";
  read_only: boolean;
  version: string;
  min_version: string;
  account: string;
  config_dir: string;
  models: string[];
  efforts: ReasoningEffort[];
  settings: ChatEngineSettings;
}

export interface ChatEngineSettings {
  enabled: boolean;
  /** Empty leaves the choice to the engine. */
  model: string;
  effort: ReasoningEffort | "";
}

export interface ChatToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status?: "pending" | "running" | "done" | "error" | "denied" | "awaiting_approval";
  output?: string;
  summary?: string;
}

export interface TokenUsage {
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  cache_hit_tokens?: number;
  cache_miss_tokens?: number;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant" | "tool" | "system_event";
  content: string;
  reasoning: string;
  tool_calls: ChatToolCall[];
  tool_call_id?: string;
  tool_name?: string;
  status: string;
  error?: string;
  usage?: TokenUsage | null;
  created_at: string;
}

export interface AgentStreamEvent {
  type:
    | "message_start"
    | "reasoning_delta"
    | "content_delta"
    | "tool_call"
    | "tool_result"
    | "command_approval_required"
    | "tool_approval_required"
    | "workspace_mutated"
    | "usage"
    | "done"
    | "error";
  seq?: number;
  message_id?: string;
  delta?: string;
  tool_call?: ChatToolCall;
  approval_id?: string;
  tool_name?: string;
  title?: string;
  summary?: string;
  details?: Record<string, unknown>;
  command?: string;
  cwd?: string;
  module_type?: string;
  workspace_id?: string;
  step_limit_reached?: boolean;
  max_steps?: number;
  cancelled?: boolean;
  finish_reason?: string;
  error?: string;
  session?: ChatSession;
  usage?: TokenUsage | null;
}

export interface AgentPresetGoal {
  id: string;
  module_type: string;
  label_zh: string;
  label_en: string;
  prompt: string;
  target_hint?: string;
}

export interface SessionTreeWorkspace {
  id: string;
  title: string;
  subject: string;
  folder_id: string;
  has_agents_md: boolean;
  sessions: ChatSession[];
}

export interface SessionTreeFolder {
  id: string;
  name: string;
  sort_order: number;
  has_agents_md: boolean;
  workspaces: SessionTreeWorkspace[];
}

export interface SessionTreeModule {
  module_type: string;
  folders: SessionTreeFolder[];
  ungrouped_workspaces: SessionTreeWorkspace[];
}

export interface AgentsMdPayload {
  module_type: string;
  workspace_id: string;
  exists: boolean;
  path: string;
  content: string;
}

export interface FolderAgentsMdPayload {
  module_type: string;
  folder_id: string;
  exists: boolean;
  path: string;
  content: string;
}

export interface JobRecord {
  id: string;
  kind: string;
  workspace_id: string;
  title: string;
  status: "queued" | "running" | "cancelling" | "cancelled" | "done" | "failed";
  progress: number;
  indeterminate?: boolean;
  progress_current?: number | null;
  progress_total?: number | null;
  progress_unit?: string;
  cancellable?: boolean;
  supports_rollback?: boolean;
  message: string;
  stage?: string;
  started_at?: string;
  finished_at?: string;
  created_at?: string;
  /** Seconds spent running, and waiting for something another job holds. */
  run_seconds?: number;
  wait_seconds?: number;
  wait_reason?: string;
  logs: string[];
  result?: Record<string, unknown>;
  error?: string;
}

export type ModuleRole = "framework" | "source" | "target" | "tool";

export interface ManagedModuleSummary {
  id: string;
  name: string;
  description: string;
  role: ModuleRole;
  api_prefix: string;
  status: string;
  uses: string[];
  /** The kinds of material it offers for mapping. */
  materials: string[];
  mapping_target: { target_type: string; accepts: string[] } | null;
  supports_workspaces: boolean;
  supports_agent_dock: boolean;
  supports_directory_sidebar: boolean;
  has_module_settings: boolean;
  togglable: boolean;
  active_count: number;
  archived_count: number;
}

export interface ModuleActiveItem {
  id: string;
  title: string;
  slug: string;
  subject: string;
  status: string;
  updated_at: string;
  session_count: number;
}

export interface ModuleArchivedItem {
  archive_name: string;
  module_type: string;
  original_id: string;
  title: string;
  slug: string;
  subject: string;
  archived_at: string;
  has_meta_file: boolean;
  session_count: number;
}

export interface ModuleItemsResponse {
  module_id: string;
  active: ModuleActiveItem[];
  archived: ModuleArchivedItem[];
}

export interface QuizDimensionSpec {
  key: string;
  label: string;
}

export type QuizPlayModeId =
  | "sequential_card"
  | "list_fill"
  | "visual_grid_match"
  | "visual_grid_recall";

export interface QuizToolSettings {
  default_shuffle: boolean;
  auto_advance_on_locate_correct: boolean;
  default_visual_play_mode?: QuizPlayModeId;
  sequential_max_retries?: number;
  allow_fuzzy_spelling?: boolean;
}

export interface QuizDeckSummary {
  id: string;
  slug: string;
  title: string;
  description: string;
  question_type: string;
  source_type: string;
  source_ref: string;
  version: number;
  workspace_path: string;
  folder_id?: string;
  sort_order?: number;
  tags: string[];
  meta?: Record<string, unknown>;
  status: string;
  dimensions?: QuizDimensionSpec[];
  item_count: number;
  /** Any item has a picture or a chemical structure. */
  has_visual?: boolean;
  /** Items currently under review, and those whose review is paused. */
  review_count?: number;
  paused_count?: number;
  attempt_count?: number;
  last_attempt_at?: string;
  created_at: string;
  updated_at: string;
}

export interface QuizItemRecord {
  id: string;
  deck_id: string;
  section_title: string;
  section_order: number;
  item_order: number;
  prompt: string;
  answer_canonical: string;
  aliases: string[];
  payload: Record<string, unknown>;
  asset_ref: string;
  card_id: string;
  has_card: boolean;
  review?: ReviewState | null;
  created_at?: string;
  updated_at?: string;
}

export interface QuizAnswerCheckResult {
  correct: boolean;
  matched_answer: string;
  normalized_input: string;
  expected_canonical: string;
  match_type: "exact" | "alias" | "fuzzy" | "none";
  similarity: number;
  feedback: string;
  item_id: string;
  deck_id: string;
  aliases: string[];
  card_id: string;
  has_card: boolean;
  explanation: string;
  dimension_key?: string | null;
  review: ReviewState | null;
}

export interface QuizAttemptRecord {
  id: string;
  deck_id: string;
  mode: string;
  score: number;
  total: number;
  duration_sec: number;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface QuizValidationIssue {
  level: "error" | "warning";
  path: string;
  code: string;
  message: string;
}

export interface QuizValidationResult {
  valid: boolean;
  errors: QuizValidationIssue[];
  warnings: QuizValidationIssue[];
  summary: Record<string, unknown>;
}

export interface QuizIngestionResult {
  mode: "draft" | "commit";
  status: string;
  deck_id: string;
  slug: string;
  version: number;
  draft_id: string;
  audit_id: string;
  items_imported: number;
  cards_upserted: number;
  cards_linked: number;
  warnings: QuizValidationIssue[];
}

export interface QuizDraftRecord {
  id: string;
  source_type: string;
  title: string;
  payload: Record<string, unknown>;
  warnings: QuizValidationIssue[];
  status: "pending" | "committed" | "discarded";
  created_at: string;
  updated_at: string;
}

export interface QuizMatchInputResult {
  item_id?: string;
  item?: QuizItemRecord | null;
  item_ids?: string[];
  matched_item_ids?: string[];
  matched_items?: Array<QuizItemRecord | { id?: string; item_id?: string } | string>;
  matches?: Array<{ id?: string; item_id?: string; [key: string]: unknown }>;
  has_longer?: boolean;
  [key: string]: unknown;
}

export interface QuizImporterDraftResult {
  draft_id: string;
  status?: string;
  title?: string;
  item_count?: number;
  items_imported?: number;
  items_count?: number;
  cards_upserted?: number;
  cards_linked?: number;
  cards_count?: number;
  pages_processed?: number;
  ocr_used?: boolean;
  parser?: string;
  has_svg?: boolean;
  missing_pictures?: number;
  warnings?: Array<string | QuizValidationIssue | { path?: string; message?: string }>;
  summary?: Record<string, unknown>;
}

export interface QuizPrivateCard {
  id: string;
  card_type: "word" | "country" | "generic";
  canonical_name: string;
  disambiguation_hint: string;
  structured: Record<string, unknown>;
  body_md: string;
  aliases: Array<{ alias_raw: string; alias_norm: string; priority: number }>;
  created_at: string;
  updated_at: string;
}

export type RestoreConflictReason =
  | "slug_exists"
  | "title_exists"
  | "id_exists"
  | "dir_exists";

export interface RestoreConflictItem {
  id: string;
  title: string;
  slug: string;
}

export interface ArchiveRestoreCheckResult {
  archive_name: string;
  can_restore_directly: boolean;
  has_conflict: boolean;
  conflict_reason: RestoreConflictReason | null;
  conflicting_active_item: RestoreConflictItem | null;
  suggested_title: string;
  suggested_slug: string;
  will_preserve_id: boolean;
  linked_session_count: number;
}

export type ArchiveRestoreStrategy =
  | "direct"
  | "rename"
  | "auto_suffix"
  | "archive_and_overwrite";

export interface ArchiveRestoreRequest {
  strategy: ArchiveRestoreStrategy;
  new_title?: string | null;
  new_slug?: string | null;
}

export interface ArchiveRestoreResult {
  ok: boolean;
  module_id: string;
  restored_item: {
    id: string;
    title: string;
    slug: string;
    subject: string;
    status: string;
  };
  preserved_original_id: boolean;
  displaced_archive_name: string | null;
}

export interface ArchiveLinkedSession {
  id: string;
  title: string;
  archived: boolean;
  message_count: number;
  updated_at: string;
}

export interface ArchiveSessionsPreview {
  archive_name: string;
  module_id: string;
  original_id: string;
  sessions: ArchiveLinkedSession[];
}

export interface ArchivePurgeResult {
  ok: boolean;
  archive_name: string;
  deleted_sessions_count: number;
}

export interface BookSection {
  key: string;
  code: string;
  title: string;
  level: number;
  page_start: number;
  page_end: number;
  has_text: boolean;
  item_count: number;
  pending: number;
}

export interface MaterialItem {
  id: string;
  kind: string;
  text: string;
  page: number;
  flagged: boolean;
}

export interface Correction extends TextDoubt {
  page: number;
}

export interface SectionItems {
  key: string;
  code: string;
  title: string;
  page_start: number;
  page_end: number;
  items: MaterialItem[];
  corrections: Correction[];
}

export interface PageImageData {
  page: number;
  image: string;
  boxes: [number, number, number, number][];
}

/** A kind of material and the module that offers it. */
export interface MaterialKind {
  module: string;
  kind: string;
}

export interface MaterialSource extends MaterialKind {
  can_prepare: boolean;
  has_settings: boolean;
  /** Wording as [Chinese, English]; empty strings if the source has none. */
  label: [string, string];
  unavailable_label: [string, string];
  hint: [string, string];
}

/** What holds the material, such as a book. */
export interface MaterialContainer {
  id: string;
  title: string;
  /** Empty for none. */
  folder_id: string;
}

/** A row of a container's contents; with an empty `key` it is only a heading. */
export interface MaterialUnit {
  key: string;
  label: string;
  page: number;
  state: "ready" | "not_prepared" | "unavailable";
  item_count: number;
  pending: number;
  children: MaterialUnit[];
}

/** A chosen unit; `workspace_id` is its container. */
export interface MaterialUnitRef extends MaterialKind {
  workspace_id: string;
  key: string;
}

export interface MaterialSettings {
  model: string;
  prompt: string;
  default_prompt: string;
}

export interface RunItem extends MaterialItem {
  n: number;
  /** An unsure reading waits for the user; the item cannot be approved before that. */
  blocked: boolean;
  doubts: (TextDoubt & { page?: number })[];
  source: MaterialKind;
  key: string;
  workspace_id: string;
  book: string;
  short: string;
  /** Only what the mapping remembers is left of it: it can be rejected but not approved. */
  gone?: boolean;
}

export interface RunCard {
  cid: string;
  title: string;
  aliases: string[];
  parent: string;
  existing_id: string;
  existing_title: string;
  as_new: boolean;
  covers: string;
  ns: number[];
  include: boolean;
  card_id: string;
}

export interface RunCardView extends RunCard {
  body: string;
  draft: null | {
    md: string;
    model: string;
    written: "" | "replace" | "append" | "keep";
    read?: boolean;
    edited?: boolean;
    rendered: string;
    unused: RunItem[];
    unsupported: string[];
    /** Items on the card that the draft was not written from; 0 while the card has no text. */
    outside: number;
    /** Different values for one quantity: how many are shown side by side, and which are not. */
    differs: { shown: number; missing: number[][] };
    /** The draft adds to the text the card has, instead of being a text of its own. */
    update: boolean;
  } & Partial<DraftUpdate>;
}

/** What a draft that adds to a text would do to it, and what the program checked. */
export interface DraftUpdate {
  /** The text it was written for. */
  before: string;
  segments: { kind: "same" | "cited" | "added" | "changed" | "removed"; markdown: string; before: string }[];
  /** The sources of the text so far, and the labels of those that would be gone. */
  kept: { total: number; lost: string[] };
  added: { total: number; used: number };
  /** Items that read differently now, in statements the draft left as they were. */
  changed_left: (RunItem & { was: string })[];
  books: { book: string; total: number; new: number; same: number }[];
  /** The text was changed since, so the draft cannot be written. */
  outdated: boolean;
}

export type CardItemState = "written" | "changed" | "new" | "unused" | "gone";

export interface CardMaterial {
  items: {
    id: string;
    workspace_id: string;
    book: string;
    short: string;
    kind: string;
    page: number;
    text: string;
    state: CardItemState;
  }[];
  counts: Record<CardItemState, number>;
}

export interface CardVersion {
  id: string;
  body: string;
  created_at: string;
}

export interface ItemHome {
  cids: string[];
  confident: boolean;
  approved: boolean;
  reason: string;
  dropped: boolean;
  /** With these, every target of an item is approved or rejected on its own. */
  approved_cids?: string[];
  stale_cids?: string[];
  rejected_cids?: string[];
  confident_cids?: string[];
  /** Approved without the user: for the whole item, or by target. */
  auto?: boolean;
  auto_cids?: string[];
  /** What the model said about a target, by target. */
  notes?: Record<string, string>;
}

export interface Duplicate {
  id: string;
  ns: number[];
  type: "same" | "differs";
  confident: boolean;
  note: string;
  status: "" | "approved" | "rejected";
  /** Approved without the user. */
  auto?: boolean;
  /** With items the card had before this pass. */
  cross?: boolean;
}

export type DuplicateAction = "approve" | "reject" | "same" | "differs" | "reopen";

export interface MappingRun {
  id: string;
  /** After approving: the items left out because their text is unchecked. */
  skipped?: number;
  sections: { workspace_id: string; book: string; key: string; code: string; title: string; count: number }[];
  chat: { role: "ai" | "user"; text: string; cards?: RunCard[]; applied?: boolean | null }[];
  confirmed: boolean;
  assigned: boolean;
  assignments: Record<string, ItemHome>;
  duplicates: Duplicate[];
  items: RunItem[];
  /** Items the cards had before, which repeats refer to. */
  others: RunItem[];
  /** Set for a pass that only brings the text of one card up to date. */
  update_of: string;
  missing: number;
  /** How much of what waits is certain enough to be confirmed by the rule. */
  by_rule: number;
  cards: RunCardView[];
}

export interface MappingRunSummary {
  id: string;
  created_at: string;
  sections: string[];
  confirmed: boolean;
  items: number;
  cards: number;
  assigned: boolean;
  /** Items with a proposed home that nobody approved yet. */
  waiting: number;
  drafts: number;
  written: number;
  /** The card, if the pass only brings its text up to date. */
  update_of: string;
  /** The model and time of the last call of each step; empty for passes from before this was kept. */
  steps: Partial<Record<"card" | "assign" | "draft", { model: string; seconds: number }>>;
}

export interface MappingSettings {
  settings: Record<string, string | boolean> & { book_names?: Record<string, string> };
  defaults: Record<"card" | "assign" | "draft", string>;
  /** The books on the cards; `short` is what citations call them. */
  books: { id: string; title: string; short: string }[];
}

const TEXTBOOK_WS = "/api/modules/textbook/workspaces";
const MATERIALS_API = "/api/materials";
const materialUrl = (source: MaterialKind) =>
  `${MATERIALS_API}/${encodeURIComponent(source.module)}/${encodeURIComponent(source.kind)}`;
const MAPPING_API = "/api/knowledge/mapping";
const sectionUrl = (ws: string, key: string) =>
  `${TEXTBOOK_WS}/${encodeURIComponent(ws)}/sections/${encodeURIComponent(key)}`;
const runUrl = (id: string) => `${MAPPING_API}/runs/${encodeURIComponent(id)}`;

import { hostBridge } from "./api/hostBridge";

/** A request the backend refused; ``code`` is set where the reason has one. */
export class RequestError extends Error {
  constructor(message: string, readonly code = "") {
    super(message);
  }
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const base = await hostBridge.getBackendUrl();
  const targetUrl = url.startsWith("http://") || url.startsWith("https://") ? url : `${base}${url}`;
  const res = await fetch(targetUrl, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    let code = "";
    try {
      const err = await res.json();
      msg = err.detail?.message || err.detail || JSON.stringify(err);
      code = err.detail?.code || "";
    } catch {
      msg = await res.text();
    }
    throw new RequestError(msg, code);
  }
  return res.json();
}

const reviewQuery = (modules: string[]) =>
  modules.map((id) => `modules=${encodeURIComponent(id)}`).join("&");

const jsonBody = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const PAPERS_API = "/api/modules/past_papers";
const VIDEO_API = "/api/modules/video_notes";
const videoNotesUrl = (id: string, template: string, version: number) =>
  `${VIDEO_API}/workspaces/${id}/notes/${template}/versions/${version}`;

async function consumeAgentSseStream(
  res: Response,
  onEvent: (ev: AgentStreamEvent) => void
): Promise<void> {
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = err.detail || JSON.stringify(err);
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  if (!res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  const emitBlock = (rawBlock: string) => {
    const block = rawBlock.trim();
    if (!block) return;
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("data:")) {
        const raw = line.slice(5).trim();
        if (!raw) continue;
        try {
          onEvent(JSON.parse(raw) as AgentStreamEvent);
        } catch {
          // ignore malformed SSE line
        }
      }
    }
  };
  const drainBuffer = (flushAll = false) => {
    let sepIdx = buf.search(/\r?\n\r?\n/);
    while (sepIdx !== -1) {
      const sepMatch = buf.slice(sepIdx).match(/^\r?\n\r?\n/);
      const sepLen = sepMatch ? sepMatch[0].length : 2;
      emitBlock(buf.slice(0, sepIdx));
      buf = buf.slice(sepIdx + sepLen);
      sepIdx = buf.search(/\r?\n\r?\n/);
    }
    if (flushAll && buf.trim()) {
      emitBlock(buf);
      buf = "";
    }
  };
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    drainBuffer(false);
  }
  buf += decoder.decode();
  drainBuffer(true);
}

export const api = {
  // Global Settings
  getStorage: () => req<StorageSettings>("/api/global/storage"),
  getAgentSettings: () => req<AgentSettings>("/api/global/agent"),
  updateAgentSettings: (body: AgentSettings) =>
    req<AgentSettings>("/api/global/agent", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getSpeech: () => req<SpeechStatus>("/api/global/speech"),
  updateSpeech: (body: Partial<SpeechSettings & { api_key: string }>) =>
    req<SpeechStatus>("/api/global/speech", jsonBody("PUT", body)),
  checkSpeech: () => req<SpeechCheck>("/api/global/speech/check", { method: "POST" }),
  updateStorage: (body: { data_root: string; obsidian_vault_path: string }) =>
    req<StorageSettings>("/api/global/storage", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  migrateDataRoot: (targetPath: string) =>
    req<StorageMigrationResult>("/api/global/storage/migrate-data-root", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_path: targetPath }),
    }),
  migrateObsidianVault: (targetPath: string) =>
    req<StorageMigrationResult>("/api/global/storage/migrate-obsidian", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_path: targetPath }),
    }),
  pickFolderFallback: (initialDir?: string) =>
    req<{ path: string | null }>("/api/global/pick-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial_dir: initialDir || "" }),
    }),
  listLLMProfiles: () => req<LLMProfile[]>("/api/global/llm-profiles"),
  createLLMProfile: (body: Record<string, unknown>) =>
    req<LLMProfile>("/api/global/llm-profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateLLMProfile: (id: string, body: Record<string, unknown>) =>
    req<LLMProfile>(`/api/global/llm-profiles/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteLLMProfile: (id: string) =>
    req<{ deleted: boolean }>(`/api/global/llm-profiles/${id}`, { method: "DELETE" }),
  testLLMProfile: (id: string) =>
    req<{ ok: boolean; reply?: string; latency_ms?: number; error?: string }>(
      `/api/global/llm-profiles/${id}/test`,
      { method: "POST" }
    ),

  // Global OCR Model Pool
  listOCRProfiles: () => req<OCRProfile[]>("/api/global/ocr-profiles"),
  createOCRProfile: (body: Partial<OCRProfile>) =>
    req<OCRProfile>("/api/global/ocr-profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateOCRProfile: (id: string, body: Partial<OCRProfile>) =>
    req<OCRProfile>(`/api/global/ocr-profiles/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteOCRProfile: (id: string) =>
    req<{ deleted: boolean }>(`/api/global/ocr-profiles/${id}`, { method: "DELETE" }),
  testOCRProfile: (id: string) =>
    req<{ ok: boolean; detail?: string }>(`/api/global/ocr-profiles/${id}/test`, { method: "POST" }),
  ocrServiceStatus: (id: string) => req<OCRServiceStatus>(`/api/global/ocr-profiles/${id}/service`),
  ocrServiceStart: (id: string) =>
    req<OCRServiceStatus>(`/api/global/ocr-profiles/${id}/start`, { method: "POST" }),
  ocrServiceStop: (id: string) =>
    req<OCRServiceStatus>(`/api/global/ocr-profiles/${id}/stop`, { method: "POST" }),

  // Modules Manager
  listModuleAttention: () =>
    req<ModuleAttentionStatus[]>("/api/modules-manager/attention"),
  listManagedModules: () =>
    req<ManagedModuleSummary[]>("/api/modules-manager/modules"),
  listModuleItems: (moduleId: string) =>
    req<ModuleItemsResponse>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/items`
    ),
  archiveModuleItem: (moduleId: string, itemId: string) =>
    req<{ deleted: boolean; id: string; archived_to: string }>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/items/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    ),

  // Memory Quiz
  getQuizSettings: () => req<QuizToolSettings>("/api/modules/quiz/settings"),
  updateQuizSettings: (body: Partial<QuizToolSettings>) =>
    req<QuizToolSettings>("/api/modules/quiz/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listQuizDecks: () => req<QuizDeckSummary[]>("/api/modules/quiz/decks"),
  getQuizDeck: (deckId: string) =>
    req<QuizDeckSummary>(`/api/modules/quiz/decks/${encodeURIComponent(deckId)}`),
  moveQuizDecks: (deckIds: string[], folderId: string) =>
    req<{ moved: number; deck_ids: string[]; folder_id: string }>(
      "/api/modules/quiz/decks/move",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ deck_ids: deckIds, folder_id: folderId }),
      }
    ),
  batchArchiveQuizDecks: (deckIds: string[]) =>
    req<{
      archived_count: number;
      archived: Array<{ id: string; archived_to: string }>;
      not_found: string[];
      errors: Array<{ id: string; error: string }>;
    }>("/api/modules/quiz/decks/batch-archive", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ deck_ids: deckIds }),
    }),
  createQuizDeck: (body: {
    title: string;
    description?: string;
    question_type?: string;
    tags?: string[];
    meta?: Record<string, unknown>;
  }) =>
    req<QuizDeckSummary>("/api/modules/quiz/decks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateQuizDeck: (
    deckId: string,
    body: {
      title?: string;
      description?: string;
      tags?: string[];
      meta?: Record<string, unknown>;
    }
  ) =>
    req<QuizDeckSummary>(`/api/modules/quiz/decks/${encodeURIComponent(deckId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteQuizDeck: (deckId: string) =>
    req<{ deleted: boolean; id: string; archived_to: string }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}`,
      { method: "DELETE" }
    ),
  exportQuizDeck: (deckId: string, includeCards = true) =>
    req<Record<string, unknown>>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/export?include_cards=${includeCards ? "true" : "false"}`
    ),
  listQuizDeckItems: (deckId: string) =>
    req<{ deck_id: string; items: QuizItemRecord[]; dimensions?: QuizDimensionSpec[] }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items`
    ),
  createQuizDeckItem: (
    deckId: string,
    body: {
      section_title?: string;
      section_order?: number;
      item_order?: number;
      prompt: string;
      answer_canonical: string;
      aliases?: string[];
      payload?: Record<string, unknown>;
      asset_ref?: string;
      card_id?: string;
    }
  ) =>
    req<QuizItemRecord>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  updateQuizDeckItem: (
    deckId: string,
    itemId: string,
    body: {
      section_title?: string;
      section_order?: number;
      item_order?: number;
      prompt?: string;
      answer_canonical?: string;
      aliases?: string[];
      payload?: Record<string, unknown>;
      asset_ref?: string;
      card_id?: string;
    }
  ) =>
    req<QuizItemRecord>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items/${encodeURIComponent(itemId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  deleteQuizDeckItem: (deckId: string, itemId: string) =>
    req<{ deleted: boolean; item_id?: string; id?: string; undo_token: string }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    ),
  restoreQuizDeckItem: (deckId: string, undoToken: string) =>
    req<{ restored: boolean; item_id: string }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/items/restore`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ undo_token: undoToken }),
      }
    ),
  matchQuizDeckInput: (
    deckId: string,
    userInput: string,
    answeredItemIds?: string[],
    options?: { dimension_key?: string; exact_only?: boolean }
  ) =>
    req<QuizMatchInputResult>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/match-input`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_input: userInput,
          answered_item_ids: answeredItemIds,
          ...options,
        }),
      }
    ),
  fetchJetPunkUrl: (body: { url: string; title?: string; tags?: string[] }) =>
    req<QuizImporterDraftResult>("/api/modules/quiz/importers/jetpunk/fetch-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  importJetPunkLocal: (body: {
    file_path?: string;
    svg_path?: string;
    html_content?: string;
    filename?: string;
    source_url?: string;
    title?: string;
    tags?: string[];
  }) =>
    req<QuizImporterDraftResult>("/api/modules/quiz/importers/jetpunk/import-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  importWordbookLocal: (body: {
    file_path: string;
    title?: string | null;
    tags?: string[];
    ocr_profile_id?: string;
    llm_profile_id?: string;
    max_pages?: number | null;
  }) =>
    req<JobRecord>("/api/modules/quiz/importers/wordbook/import-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  checkQuizAnswer: (
    deckId: string,
    itemId: string,
    userInput: string,
    dimensionKey?: string
  ) =>
    req<QuizAnswerCheckResult>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/check-answer`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          dimensionKey
            ? { item_id: itemId, user_input: userInput, dimension_key: dimensionKey }
            : { item_id: itemId, user_input: userInput }
        ),
      }
    ),
  createQuizAttempt: (
    deckId: string,
    body: {
      mode?: string;
      score: number;
      total: number;
      duration_sec: number;
      detail?: Record<string, unknown>;
    }
  ) =>
    req<QuizAttemptRecord>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/attempts`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  listQuizAttempts: (deckId: string, limit = 20) =>
    req<{ attempts: QuizAttemptRecord[] }>(
      `/api/modules/quiz/decks/${encodeURIComponent(deckId)}/attempts?limit=${limit}`
    ),
  getQuizItem: (itemId: string) =>
    req<{ item: QuizItemRecord; deck: QuizDeckSummary; dimensions: QuizDimensionSpec[] }>(
      `/api/modules/quiz/items/${encodeURIComponent(itemId)}`
    ),
  /** Adds whole decks or single items to review, or pauses or resumes them. */
  changeQuizReview: (
    action: "add" | "pause" | "resume",
    target: { deck_ids?: string[]; item_ids?: string[] }
  ) =>
    req<{ changed: string[]; added: number; resumed: number; existing: number }>(
      "/api/modules/quiz/review",
      jsonBody("POST", { action, ...target })
    ),
  readLocalQuizJson: (path: string) =>
    req<{ path: string; content: string; payload: Record<string, unknown> }>(
      "/api/modules/quiz/importers/json/read-local",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }),
      }
    ),
  validateQuizImport: (payload: Record<string, unknown>) =>
    req<QuizValidationResult>("/api/modules/quiz/import/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload }),
    }),
  ingestQuizImport: (body: {
    payload: Record<string, unknown>;
    mode: "draft" | "commit";
    conflict_policy?: "reject" | "create_new" | "new_version";
  }) =>
    req<QuizIngestionResult>("/api/modules/quiz/import/ingest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listQuizDrafts: (status?: string) =>
    req<{ drafts: QuizDraftRecord[] }>(
      `/api/modules/quiz/drafts${status ? `?status=${encodeURIComponent(status)}` : ""}`
    ),
  getQuizDraft: (draftId: string) =>
    req<QuizDraftRecord>(`/api/modules/quiz/drafts/${encodeURIComponent(draftId)}`),
  updateQuizDraft: (
    draftId: string,
    body: { title?: string; payload?: Record<string, unknown> }
  ) =>
    req<QuizDraftRecord>(`/api/modules/quiz/drafts/${encodeURIComponent(draftId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  commitQuizDraft: (
    draftId: string,
    conflictPolicy: "reject" | "create_new" | "new_version" = "reject"
  ) =>
    req<QuizIngestionResult>(
      `/api/modules/quiz/drafts/${encodeURIComponent(draftId)}/commit`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conflict_policy: conflictPolicy }),
      }
    ),
  discardQuizDraft: (draftId: string) =>
    req<QuizDraftRecord>(`/api/modules/quiz/drafts/${encodeURIComponent(draftId)}`, {
      method: "DELETE",
    }),
  getQuizCard: (cardId: string) =>
    req<QuizPrivateCard>(`/api/modules/quiz/cards/${encodeURIComponent(cardId)}`),
  upsertQuizCard: (body: {
    id?: string;
    card_type?: "word" | "country" | "generic";
    canonical_name: string;
    disambiguation_hint?: string;
    aliases?: string[];
    structured?: Record<string, unknown>;
    body_md?: string;
  }) =>
    req<QuizPrivateCard>("/api/modules/quiz/cards/upsert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  checkArchiveRestore: (
    moduleId: string,
    archiveName: string,
    body?: ArchiveRestoreRequest
  ) =>
    req<ArchiveRestoreCheckResult>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}/check-restore`,
      body
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        : { method: "POST" }
    ),
  restoreArchive: (
    moduleId: string,
    archiveName: string,
    body: ArchiveRestoreRequest
  ) =>
    req<ArchiveRestoreResult>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}/restore`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  previewArchiveSessions: (moduleId: string, archiveName: string) =>
    req<ArchiveSessionsPreview>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}/sessions`
    ),
  purgeArchive: (
    moduleId: string,
    archiveName: string,
    deleteSessions = false
  ) =>
    req<ArchivePurgeResult>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}?delete_sessions=${deleteSessions ? "true" : "false"}`,
      { method: "DELETE" }
    ),

  // Sections and items of a textbook
  listSections: (ws: string) => req<BookSection[]>(`${TEXTBOOK_WS}/${encodeURIComponent(ws)}/sections`),
  extractSections: (ws: string, keys: string[]) =>
    req<JobRecord>(`${TEXTBOOK_WS}/${encodeURIComponent(ws)}/sections/extract`, jsonBody("POST", { keys })),
  getSectionItems: (ws: string, key: string) => req<SectionItems>(`${sectionUrl(ws, key)}/items`),
  decideCorrection: (ws: string, key: string, id: string, decision: DoubtDecision, custom = "") =>
    req<SectionItems>(
      `${sectionUrl(ws, key)}/corrections/${encodeURIComponent(id)}`,
      jsonBody("POST", { decision, custom })
    ),
  /** Accepts or keeps the chosen corrections, or takes their decisions back. */
  decideCorrections: (ws: string, key: string, ids: string[], decision: "accept" | "keep" | "") =>
    req<SectionItems>(`${sectionUrl(ws, key)}/decide-corrections`, jsonBody("POST", { ids, decision })),
  acceptConfident: (ws: string, key: string) =>
    req<SectionItems>(`${sectionUrl(ws, key)}/accept-confident`, { method: "POST" }),
  getDefaultItemPrompt: () => req<{ default: string }>("/api/modules/textbook/item-prompt"),

  // Material of any module, found by module and kind
  listMaterialSources: () => req<MaterialSource[]>(`${MATERIALS_API}/sources`),
  listMaterialContainers: (source: MaterialKind) =>
    req<{ groups: { id: string; name: string }[]; containers: MaterialContainer[] }>(
      `${materialUrl(source)}/containers`
    ),
  listMaterialUnits: (source: MaterialKind, container: string) =>
    req<MaterialUnit[]>(`${materialUrl(source)}/containers/${encodeURIComponent(container)}/units`),
  prepareMaterial: (source: MaterialKind, container: string, keys: string[]) =>
    req<JobRecord>(
      `${materialUrl(source)}/containers/${encodeURIComponent(container)}/prepare`,
      jsonBody("POST", { keys })
    ),
  decideMaterialDoubt: (item: RunItem, doubtId: string, decision: string, custom = "") =>
    req<{ ok: boolean }>(
      `${materialUrl(item.source)}/containers/${encodeURIComponent(item.workspace_id)}/units/${encodeURIComponent(item.key)}/doubts/${encodeURIComponent(doubtId)}`,
      jsonBody("POST", { decision, custom })
    ),
  /** Citations only name the container, so the source is not needed. */
  getMaterialPage: (container: string, page: number, find = "") =>
    req<PageImageData>(
      `${MATERIALS_API}/containers/${encodeURIComponent(container)}/pages/${page}/image?find=${encodeURIComponent(find)}`
    ),
  getMaterialSettings: (source: MaterialKind) => req<MaterialSettings>(`${materialUrl(source)}/settings`),
  saveMaterialSettings: (source: MaterialKind, values: { model: string; prompt: string }) =>
    req<MaterialSettings>(`${materialUrl(source)}/settings`, jsonBody("PUT", values)),

  // Mapping material onto knowledge cards
  getMappingSettings: () => req<MappingSettings>(`${MAPPING_API}/settings`),
  saveMappingSettings: (patch: Record<string, string | boolean | Record<string, string>>) =>
    req<MappingSettings>(`${MAPPING_API}/settings`, jsonBody("PUT", patch)),
  listMappingRuns: () => req<MappingRunSummary[]>(`${MAPPING_API}/runs`),
  createMappingRun: (sections: MaterialUnitRef[]) =>
    req<{ run_id: string }>(`${MAPPING_API}/runs`, jsonBody("POST", { sections })),
  getMappingRun: (id: string) => req<MappingRun>(runUrl(id)),
  deleteMappingRun: (id: string) => req<{ deleted: boolean }>(runUrl(id), { method: "DELETE" }),
  proposeRunCards: (id: string) => req<JobRecord>(`${runUrl(id)}/cards/propose`, { method: "POST" }),
  saveRunCards: (id: string, cards: RunCard[]) =>
    req<MappingRun>(`${runUrl(id)}/cards`, jsonBody("PUT", { cards })),
  sendRunChat: (id: string, message: string) =>
    req<JobRecord>(`${runUrl(id)}/chat`, jsonBody("POST", { message })),
  decideRunChat: (id: string, index: number, apply: boolean) =>
    req<MappingRun>(`${runUrl(id)}/chat/${index}`, jsonBody("POST", { apply })),
  confirmRunCards: (id: string) => req<{ run: MappingRun }>(`${runUrl(id)}/confirm`, { method: "POST" }),
  assignRunItems: (id: string) => req<JobRecord>(`${runUrl(id)}/assign`, { method: "POST" }),
  changeRunHomes: (
    id: string,
    body: { action: "approve" | "remove" | "set" | "drop" | "restore" | "reopen"; numbers: number[]; cids?: string[]; cid?: string }
  ) => req<MappingRun>(`${runUrl(id)}/homes`, jsonBody("POST", body)),
  addRunCard: (id: string, title: string, numbers: number[]) =>
    req<MappingRun>(`${runUrl(id)}/new-card`, jsonBody("POST", { title, numbers })),
  changeRunDuplicates: (id: string, ids: string[], action: DuplicateAction) =>
    req<MappingRun>(`${runUrl(id)}/duplicates`, jsonBody("POST", { ids, action })),
  confirmRunByRule: (id: string) => req<MappingRun>(`${runUrl(id)}/confirm-by-rule`, { method: "POST" }),
  writeRunDraft: (id: string, cid: string, feedback = "") =>
    req<JobRecord>(`${runUrl(id)}/drafts/${cid}`, jsonBody("POST", { feedback })),
  writeRunDraftsBatch: (
    id: string,
    body: { cids?: string[]; feedback?: string; only_missing?: boolean } = {}
  ) => req<JobRecord>(`${runUrl(id)}/drafts/write-batch`, jsonBody("POST", body)),
  applyManyDrafts: (id: string, cids: string[]) =>
    req<MappingRun & { written_count: number; skipped_existing: string[] }>(
      `${runUrl(id)}/drafts/apply-many`,
      jsonBody("POST", { cids })
    ),
  editRunDraft: (id: string, cid: string, markdown: string) =>
    req<MappingRun>(`${runUrl(id)}/drafts/${cid}`, jsonBody("PUT", { markdown })),
  markDraftRead: (id: string, cid: string) =>
    req<MappingRun>(`${runUrl(id)}/drafts/${cid}/read`, { method: "POST" }),
  decideRunDraft: (id: string, cid: string, mode: "replace" | "append" | "keep") =>
    req<MappingRun>(`${runUrl(id)}/drafts/${cid}/write`, jsonBody("POST", { mode })),

  // Jobs
  getJob: (id: string) => req<JobRecord>(`/api/jobs/${encodeURIComponent(id)}`),
  listJobs: (workspaceId?: string) =>
    req<JobRecord[]>(
      workspaceId ? `/api/jobs?workspace_id=${encodeURIComponent(workspaceId)}` : "/api/jobs"
    ),
  cancelJob: (jobId: string, rollback = false) =>
    req<JobRecord>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rollback }),
    }),

  // Textbook Module Settings & Presets
  getTextbookSettings: () => req<TextbookToolSettings>("/api/modules/textbook/settings"),
  updateTextbookSettings: (patch: Partial<TextbookToolSettings>) =>
    req<TextbookToolSettings>("/api/modules/textbook/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),
  listPresets: () => req<ExtractionPreset[]>("/api/modules/textbook/presets"),
  savePreset: (preset: ExtractionPreset) =>
    req<ExtractionPreset>("/api/modules/textbook/presets", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(preset),
    }),

  // Syllabus Module Settings
  getSyllabusSettings: () => req<SyllabusToolSettings>("/api/modules/syllabus/settings"),
  updateSyllabusSettings: (body: Partial<SyllabusToolSettings>) =>
    req<SyllabusToolSettings>("/api/modules/syllabus/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  // Syllabus Library & 3-Step Deconstruction
  listSyllabi: () => req<SyllabusSummary[]>("/api/modules/syllabus"),
  createSyllabus: (body: { title: string; subject: string }) =>
    req<SyllabusDetail>("/api/modules/syllabus", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getSyllabus: (id: string) => req<SyllabusDetail>(`/api/modules/syllabus/${id}`),
  digitizeSyllabusUpload: (id: string, file: File, pageOffset: number, ocrProfileId: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("page_offset", String(pageOffset));
    fd.append("ocr_profile_id", ocrProfileId);
    return req<{ syllabus: SyllabusSummary; job: JobRecord }>(
      `/api/modules/syllabus/${id}/digitize-upload`,
      { method: "POST", body: fd }
    );
  },
  digitizeSyllabusLocal: (id: string, filePath: string, pageOffset: number, ocrProfileId: string) =>
    req<{ syllabus: SyllabusSummary; job: JobRecord }>(
      `/api/modules/syllabus/${id}/digitize-local`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_path: filePath, page_offset: pageOffset, ocr_profile_id: ocrProfileId }),
      }
    ),
  sliceSyllabus: (id: string, sections: SyllabusSection[]) =>
    req<{ sections: SyllabusSection[]; exam_section_count: number }>(
      `/api/modules/syllabus/${id}/slice`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sections }),
      }
    ),
  extractSyllabus: (id: string, llmProfileId: string) =>
    req<JobRecord>(`/api/modules/syllabus/${id}/extract`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ llm_profile_id: llmProfileId }),
    }),
  getSyllabusMarkdown: (id: string, kind: "points" | "raw" | "toc" = "points") =>
    req<{ kind: string; exists: boolean; markdown: string }>(
      `/api/modules/syllabus/${id}/markdown?kind=${encodeURIComponent(kind)}`
    ),
  updateSyllabus: (id: string, body: { title: string; subject: string; points: SyllabusPoint[] }) =>
    req<SyllabusDetail>(`/api/modules/syllabus/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteSyllabus: (id: string) =>
    req<{ deleted: boolean; archived_to?: string }>(`/api/modules/syllabus/${id}`, {
      method: "DELETE",
    }),
  analyzeSyllabusParts: (id: string, body: { llm_profile_id?: string; use_llm?: boolean } = {}) =>
    req<SyllabusAnalyzePartsResponse>(`/api/modules/syllabus/${id}/analyze-parts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ llm_profile_id: body.llm_profile_id ?? "", use_llm: body.use_llm ?? true }),
    }),
  getSyllabusParts: (id: string) =>
    req<SyllabusPartsResponse>(`/api/modules/syllabus/${id}/parts`),
  saveSyllabusParts: (
    id: string,
    body: {
      exam_board?: string;
      spec_code?: string;
      spec_version?: string;
      route_rules?: SyllabusRouteRules;
      parts: Array<{
        id?: string;
        part_code: string;
        title: string;
        paper_codes: string[];
        requirement: "compulsory" | "optional" | "shared_meta";
        option_group: string;
        requires_part_ids: string[];
        page_ranges: SyllabusPageRange[];
        sort_order: number;
      }>;
    }
  ) =>
    req<SyllabusPartsResponse>(`/api/modules/syllabus/${id}/parts`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        exam_board: body.exam_board ?? "",
        spec_code: body.spec_code ?? "",
        spec_version: body.spec_version ?? "",
        route_rules: body.route_rules ?? {},
        parts: body.parts,
      }),
    }),
  extractSyllabusPart: (id: string, partId: string, llmProfileId = "") =>
    req<JobRecord>(
      `/api/modules/syllabus/${id}/parts/${encodeURIComponent(partId)}/extract`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ llm_profile_id: llmProfileId }),
      }
    ),
  getSyllabusPagePreview: (id: string, pdfPage: number, maxChars = 1200) =>
    req<SyllabusPagePreview>(
      `/api/modules/syllabus/${id}/page-preview?pdf_page=${encodeURIComponent(String(pdfPage))}&max_chars=${encodeURIComponent(String(maxChars))}`
    ),
  listSyllabusRoutes: (id: string) =>
    req<{ syllabus_id: string; active_route_id: string; routes: SyllabusRoute[] }>(
      `/api/modules/syllabus/${id}/routes`
    ),
  createSyllabusRoute: (
    id: string,
    body: { name: string; part_ids: string[]; is_active?: boolean }
  ) =>
    req<{ route: SyllabusRoute; validation: SyllabusRouteValidation }>(
      `/api/modules/syllabus/${id}/routes`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: body.name,
          part_ids: body.part_ids,
          is_active: body.is_active ?? false,
        }),
      }
    ),
  updateSyllabusRoute: (
    id: string,
    routeId: string,
    body: { name: string; part_ids: string[]; is_active?: boolean }
  ) =>
    req<{ route: SyllabusRoute; validation: SyllabusRouteValidation }>(
      `/api/modules/syllabus/${id}/routes/${encodeURIComponent(routeId)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: body.name,
          part_ids: body.part_ids,
          is_active: body.is_active ?? false,
        }),
      }
    ),
  deleteSyllabusRoute: (id: string, routeId: string) =>
    req<{ deleted: boolean; route_id: string }>(
      `/api/modules/syllabus/${id}/routes/${encodeURIComponent(routeId)}`,
      { method: "DELETE" }
    ),
  activateSyllabusRoute: (id: string, routeId: string) =>
    req<{ route: SyllabusRoute; validation: SyllabusRouteValidation }>(
      `/api/modules/syllabus/${id}/routes/${encodeURIComponent(routeId)}/activate`,
      { method: "POST" }
    ),
  getSyllabusPointReferences: (id: string, pointId: string) =>
    req<SyllabusPointReferences>(
      `/api/modules/syllabus/${id}/points/${encodeURIComponent(pointId)}/references`
    ),
  deleteSyllabusPoint: (
    id: string,
    pointId: string,
    body: { mode: "unbind" | "migrate"; target_point_id?: string }
  ) =>
    req<SyllabusPointDeleteResult>(
      `/api/modules/syllabus/${id}/points/${encodeURIComponent(pointId)}`,
      {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  syllabusCoverage: (id: string, routeId?: string) =>
    req<SyllabusCoverage>(
      routeId
        ? `/api/modules/syllabus/${id}/coverage?route_id=${encodeURIComponent(routeId)}`
        : `/api/modules/syllabus/${id}/coverage`
    ),
  getSyllabusMappingSummary: (id: string, routeId = "") =>
    req<SyllabusMappingSummary>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mapping/summary?route_id=${encodeURIComponent(routeId)}`
    ),
  openSyllabusReview: (id: string, body: { units: MaterialUnitRef[]; everything: boolean; route_id: string }) =>
    req<SyllabusReview>(`/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review`, jsonBody("POST", body)),
  getSyllabusReview: (id: string) =>
    req<SyllabusReview>(`/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review`),
  changeSyllabusHomes: (
    id: string,
    body: { action: string; numbers: number[]; cids?: string[]; cid?: string }
  ) =>
    req<SyllabusReview>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review/homes`,
      jsonBody("POST", body)
    ),
  confirmSyllabusByRule: (id: string) =>
    req<SyllabusReview>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review/confirm-by-rule`,
      { method: "POST" }
    ),
  listSyllabusMappings: (
    id: string,
    params?: {
      workspace_id?: string;
      point_id?: string;
      status?: MappingStatus | "";
      match_level?: MappingMatchLevel | "";
      route_id?: string;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.workspace_id) qs.set("workspace_id", params.workspace_id);
    if (params?.point_id) qs.set("point_id", params.point_id);
    if (params?.status) qs.set("status", params.status);
    if (params?.match_level) qs.set("match_level", params.match_level);
    if (params?.route_id) qs.set("route_id", params.route_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<SyllabusMappingListResponse>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mappings${suffix}`
    );
  },
  runSyllabusMappings: (
    id: string,
    body: {
      workspace_ids: string[];
      mode: "coarse" | "refined" | "both" | "stale_only";
      chapter_nos_by_workspace?: Record<string, string[]>;
      llm_profile_id?: string;
      route_id?: string;
    } | {
      /** Only what has not been asked about is, unless `remap`. */
      units: MaterialUnitRef[];
      remap: boolean;
      llm_profile_id: string;
      route_id: string;
    }
  ) =>
    req<JobRecord>(`/api/modules/syllabus/${encodeURIComponent(id)}/mappings/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  recomputeStaleMappings: (
    id: string,
    body?: { workspace_ids?: string[]; llm_profile_id?: string }
  ) =>
    req<JobRecord>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mappings/recompute-stale`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_ids: body?.workspace_ids ?? [],
          llm_profile_id: body?.llm_profile_id ?? "",
        }),
      }
    ),
  updateSyllabusMappingStatus: (
    id: string,
    mappingId: string,
    body: { status: MappingStatus; role?: MappingRole }
  ) =>
    req<SyllabusMappingItem>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mappings/${encodeURIComponent(mappingId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  publishSyllabusOutline: (
    id: string,
    body?: {
      route_id?: string;
      workspace_ids?: string[];
      include_unconfirmed?: boolean;
    }
  ) =>
    req<SyllabusPublishOutlineResult>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/publish-outline`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          route_id: body?.route_id ?? "",
          workspace_ids: body?.workspace_ids ?? [],
          include_unconfirmed: body?.include_unconfirmed ?? true,
        }),
      }
    ),
  createSyllabusFromFile: (
    file: File,
    opts: { title: string; subject: string; ocrProfileId: string; bindWorkspaceId: string }
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", opts.title);
    fd.append("subject", opts.subject);
    fd.append("ocr_profile_id", opts.ocrProfileId);
    fd.append("bind_workspace_id", opts.bindWorkspaceId);
    return req<{ syllabus: SyllabusSummary; job: JobRecord }>(
      "/api/modules/syllabus/upload",
      { method: "POST", body: fd }
    );
  },
  createSyllabusFromPath: (opts: {
    filePath: string;
    title: string;
    subject: string;
    ocrProfileId: string;
    bindWorkspaceId: string;
  }) =>
    req<{ syllabus: SyllabusSummary; job: JobRecord }>("/api/modules/syllabus/import-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_path: opts.filePath,
        title: opts.title,
        subject: opts.subject,
        ocr_profile_id: opts.ocrProfileId,
        bind_workspace_id: opts.bindWorkspaceId,
      }),
    }),

  // Textbook Workspaces & Pipeline
  listWorkspaces: () => req<any[]>("/api/modules/textbook/workspaces"),
  createWorkspace: (body: { title: string; subject: string; slug?: string }) =>
    req<any>("/api/modules/textbook/workspaces", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getWorkspace: (id: string) => req<any>(`/api/modules/textbook/workspaces/${id}`),
  uploadBook: (id: string, file: File, pageOffset: number, ocrProfileId: string, onDemand = false) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("page_offset", String(pageOffset));
    fd.append("ocr_profile_id", ocrProfileId);
    fd.append("on_demand", String(onDemand));
    return req<JobRecord>(`/api/modules/textbook/workspaces/${id}/book/upload`, {
      method: "POST",
      body: fd,
    });
  },
  importLocalBook: (id: string, filePath: string, pageOffset: number, ocrProfileId: string, onDemand = false) =>
    req<JobRecord>(`/api/modules/textbook/workspaces/${id}/book/import-local`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_path: filePath,
        page_offset: pageOffset,
        ocr_profile_id: ocrProfileId,
        on_demand: onDemand,
      }),
    }),
  findContents: (id: string, ocrProfileId: string) =>
    req<JobRecord>(
      `/api/modules/textbook/workspaces/${id}/book/find-contents`,
      jsonBody("POST", { ocr_profile_id: ocrProfileId })
    ),
  readContents: (id: string, firstPage: number, lastPage: number, ocrProfileId: string) =>
    req<JobRecord>(
      `/api/modules/textbook/workspaces/${id}/book/read-contents`,
      jsonBody("POST", { first_page: firstPage, last_page: lastPage, ocr_profile_id: ocrProfileId })
    ),
  getPdfPageImage: (id: string, page: number) =>
    req<{ image: string }>(`/api/modules/textbook/workspaces/${id}/book/pdf-pages/${page}/image`),
  recognizeChapters: (
    id: string,
    chapters: any[],
    chapterNos: string[],
    ocrProfileId: string,
    pageOffset: number
  ) =>
    req<JobRecord>(
      `/api/modules/textbook/workspaces/${id}/book/recognize`,
      jsonBody("POST", {
        chapters,
        chapter_nos: chapterNos,
        ocr_profile_id: ocrProfileId,
        page_offset: pageOffset,
      })
    ),
  sliceToc: (id: string, chapters: any[], triggerCoarseMapping: boolean, pageOffset?: number) =>
    req<{ chapters: any[]; mapping_job?: JobRecord }>(
      `/api/modules/textbook/workspaces/${id}/book/slice-toc`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chapters,
          trigger_coarse_mapping: triggerCoarseMapping,
          page_offset: pageOffset,
        }),
      }
    ),
  refineChapters: (
    id: string,
    body: {
      chapter_nos: string[];
      preset_id: string;
      custom_feedback: string;
      auto_update_mapping: boolean;
    }
  ) =>
    req<JobRecord>(`/api/modules/textbook/workspaces/${id}/chapters/refine`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getChapterMarkdown: (id: string, chapterNo: string, version?: number) =>
    req<{ exists: boolean; markdown: string; obsidian_uri: string; file_path?: string; info?: any }>(
      `/api/modules/textbook/workspaces/${id}/chapters/${chapterNo}/markdown${
        version !== undefined ? `?version=${version}` : ""
      }`
    ),
  activateChapterVersion: (id: string, chapterNo: string, version: number) =>
    req<ChapterVersionActivateResult>(
      `/api/modules/textbook/workspaces/${id}/chapters/${encodeURIComponent(chapterNo)}/versions/${version}/activate`,
      { method: "POST" }
    ),
  getWorkspaceReferences: (id: string) =>
    req<WorkspaceReferencesSummary>(
      `/api/modules/textbook/workspaces/${id}/references`
    ),
  publishToObsidian: (id: string) =>
    req<any>(`/api/modules/textbook/workspaces/${id}/publish`, { method: "POST" }),
  renameWorkspace: (id: string, body: { title: string; subject?: string }) =>
    req<any>(`/api/modules/textbook/workspaces/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteWorkspace: (id: string) =>
    req<{ deleted: boolean; archived_to?: string }>(`/api/modules/textbook/workspaces/${id}`, {
      method: "DELETE",
    }),

  // Import sources of a module
  /** The entry for the settings of an AI tool that hands content to the module. */
  getMcpConfig: (module: string) => req<Record<string, unknown>>(`/api/mcp-config/${module}`),
  listImportSources: (module: string) =>
    req<{ sources: ImportSourceState[] }>(`/api/import-sources/${module}`),
  setImportSource: (module: string, source: string, enabled: boolean) =>
    req<{ sources: ImportSourceState[] }>(
      `/api/import-sources/${module}/${source}`,
      jsonBody("PUT", { enabled })
    ),

  // Past paper question bank
  getQuestionBankSettings: () => req<QuestionBankSettings>(`${PAPERS_API}/settings`),
  /** Fields left out keep their value. */
  saveQuestionBankSettings: (patch: Partial<QuestionBankSettings>) =>
    req<QuestionBankSettings>(`${PAPERS_API}/settings`, jsonBody("PUT", patch)),
  dismissPaperWarnings: (paperId: string) =>
    req<{ ok: boolean }>(`${PAPERS_API}/papers/${paperId}/dismiss-warnings`, { method: "POST" }),
  /** The subjects whose PDFs can be cut. */
  listPdfSubjects: () => req<{ subjects: PdfSubject[] }>(`${PAPERS_API}/paper-pdf/subjects`),
  /** Null when the cover names none of the known subjects. */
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
  /** What the user has put into a set, or into one of its questions. */
  getStoredWork: (paperId: string, questionId = "") =>
    req<StoredWork>(`${PAPERS_API}/papers/${paperId}/work?question_id=${encodeURIComponent(questionId)}`),
  deletePaper: (paperId: string) =>
    req<{ removed: string }>(`${PAPERS_API}/papers/${paperId}`, { method: "DELETE" }),
  deleteQuestion: (questionId: string) =>
    req<{ removed: string }>(`${PAPERS_API}/questions/${questionId}`, { method: "DELETE" }),
  /** The job's result names under `replaced` the old version, which can be restored. */
  cutPaperAgain: (paperId: string) =>
    req<{ job: JobRecord }>(`${PAPERS_API}/papers/${paperId}/cut-again`, { method: "POST" }),
  listRemoved: () => req<{ removed: RemovedItem[]; keep_days: number }>(`${PAPERS_API}/removed`),
  /** With `replace`, the version that is there now is taken out first. */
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
  /** Opens an original PDF in the user's PDF program. */
  openPaperPdf: (paperId: string, name: string) =>
    req<{ ok: boolean }>(`${PAPERS_API}/papers/${paperId}/open/${name}`, { method: "POST" }),
  listPaperSources: () => req<{ sources: QuestionCollection[] }>(`${PAPERS_API}/sources`),
  getPaperCatalog: (collection: string) =>
    req<PaperCatalog>(`${PAPERS_API}/catalog/${collection}`),
  refreshPaperCatalog: (collection: string) =>
    req<PaperCatalog>(`${PAPERS_API}/catalog/${collection}/refresh`, { method: "POST" }),
  /** Downloads them in one job. */
  importPapers: (collection: string, papers: { series: string; paper_code: string }[]) =>
    req<{ job: JobRecord }>(`${PAPERS_API}/papers`, jsonBody("POST", { collection, papers })),
  listQuestionCollections: () =>
    req<{ collections: StoredCollection[] }>(`${PAPERS_API}/collections`),
  /** Without a question, everything in the paper that has no text yet. */
  recognisePaper: (paperId: string, profile_id: string, question_id = "", discard = false) =>
    req<{ job: JobRecord }>(
      `${PAPERS_API}/papers/${paperId}/recognise`,
      jsonBody("POST", { profile_id, question_id, discard })
    ),
  /** Without a question, everything in the paper the AI has not checked. */
  /** `again` checks one question anew; the decisions made about it are then discarded. */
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
  /** Accepts or keeps the chosen doubts, or takes their decisions back. */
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

  // Video notes
  getVideoNotesSettings: () => req<VideoNotesSettings>(`${VIDEO_API}/settings`),
  saveVideoNotesSettings: (body: Partial<VideoNotesSettings["settings"]>) =>
    req<VideoNotesSettings>(`${VIDEO_API}/settings`, jsonBody("PUT", body)),
  listVideos: () => req<VideoWorkspace[]>(`${VIDEO_API}/workspaces`),
  openVideo: (source: string) =>
    req<VideoWorkspace & { existed: boolean }>(
      `${VIDEO_API}/workspaces`,
      jsonBody("POST", { source })
    ),
  getVideo: (id: string) => req<VideoWorkspaceDetail>(`${VIDEO_API}/workspaces/${id}`),
  renameVideo: (id: string, title: string) =>
    req<VideoWorkspace>(`${VIDEO_API}/workspaces/${id}`, jsonBody("PUT", { title })),
  archiveVideo: (id: string) =>
    req<{ deleted: boolean }>(`${VIDEO_API}/workspaces/${id}`, { method: "DELETE" }),
  runVideo: (id: string, body: VideoRunRequest) =>
    req<JobRecord>(`${VIDEO_API}/workspaces/${id}/run`, jsonBody("POST", body)),
  getVideoNotes: (id: string, template: string, version: number) =>
    req<VideoNotes>(`${VIDEO_API}/workspaces/${id}/notes/${template}?version=${version}`),
  activateVideoNotes: (id: string, template: string, version: number) =>
    req<VideoNotes>(`${videoNotesUrl(id, template, version)}/activate`, { method: "POST" }),
  /** An empty decision takes the earlier one back. */
  decideVideoDoubt: (
    id: string,
    template: string,
    version: number,
    doubtId: string,
    decision: DoubtDecision,
    custom = ""
  ) =>
    req<VideoNotes>(
      `${videoNotesUrl(id, template, version)}/doubts/${doubtId}`,
      jsonBody("POST", { decision, custom })
    ),
  /** Accepts or keeps the chosen doubts, or takes their decisions back. */
  decideVideoDoubts: (
    id: string,
    template: string,
    version: number,
    ids: string[],
    decision: "accept" | "keep" | ""
  ) =>
    req<VideoNotes>(
      `${videoNotesUrl(id, template, version)}/decide-doubts`,
      jsonBody("POST", { ids, decision })
    ),
  acceptConfidentVideoDoubts: (id: string, template: string, version: number) =>
    req<VideoNotes>(`${videoNotesUrl(id, template, version)}/accept-confident`, { method: "POST" }),

  // Reasoning Traces
  listReasoning: (limit = 30) => req<ReasoningTrace[]>(`/api/jobs/reasoning?limit=${limit}`),
  clearReasoning: () => req<{ cleared: boolean }>("/api/jobs/reasoning", { method: "DELETE" }),

  // Virtual Folders (Framework Directory Sidebar)
  getKnowledgeGraph: () => req<KnowledgeGraph>("/api/knowledge/graph"),
  getKnowledgeCard: (cardId: string) =>
    req<{ id: string; title: string; aliases: string[]; body: string }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}`
    ),
  setKnowledgeCardReview: (cardId: string, action: "add" | "pause") =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/review`,
      jsonBody("POST", { action })
    ),

  addKnowledgeBranchToReview: (branchId: string) =>
    req<{ added: string[]; without_text: number; graph: KnowledgeGraph }>(
      `/api/knowledge/branches/${encodeURIComponent(branchId)}/review`,
      { method: "POST" }
    ),
  pauseKnowledgeReviews: (cardIds: string[]) =>
    req<KnowledgeGraph>("/api/knowledge/review/pause", jsonBody("POST", { card_ids: cardIds })),

  // Review (modules/review)
  getReviewSettings: () => req<ReviewSettings>("/api/modules/review/settings"),
  saveReviewSettings: (settings: ReviewSettings) =>
    req<ReviewSettings>("/api/modules/review/settings", jsonBody("PUT", settings)),
  getMaterialItemDetail: (query: {
    source_type: string;
    match_level: string;
    container: string;
    item: string;
  }) => req<MaterialItemDetail>(`${MATERIALS_API}/item-detail?${new URLSearchParams(query)}`),
  getReviewOverview: (modules: string[]) =>
    req<ReviewOverview>(`/api/modules/review/overview?${reviewQuery(modules)}`),
  getReviewItems: (modules: string[]) =>
    req<{ items: ReviewItemRow[] }>(`/api/modules/review/items?${reviewQuery(modules)}`),
  batchReview: (action: ReviewBatchAction, items: { module_id: string; item_id: string }[]) =>
    req<{ changed: number; undo: unknown }>(
      "/api/modules/review/batch",
      jsonBody("POST", { action, items })
    ),
  undoReviewBatch: (undo: unknown) =>
    req<{ undone: boolean }>("/api/modules/review/batch/undo", jsonBody("POST", undo)),
  getReviewQueue: (modules: string[], only?: { module: string; group: string }) =>
    req<ReviewQueue>(
      `/api/modules/review/queue?${reviewQuery(modules)}` +
        (only
          ? `&module=${encodeURIComponent(only.module)}&group=${encodeURIComponent(only.group)}`
          : "")
    ),
  rateReview: (body: { module_id: string; item_id: string; rating: 1 | 2 | 3; reps: number; batch?: string }) =>
    req<{ rated: boolean }>("/api/modules/review/rate", jsonBody("POST", body)),
  /** With ``only``, the last rating within that group. */
  undoReview: (modules: string[], only?: { module: string; group: string }) =>
    req<{ items: { module_id: string; item_id: string }[]; title: string }>(
      "/api/modules/review/undo",
      jsonBody("POST", { modules, ...only })
    ),
  pauseReview: (body: { module_id: string; item_id: string }) =>
    req<{ changed: boolean }>("/api/modules/review/pause", jsonBody("POST", body)),
  resumeReview: (body: { module_id: string; item_id: string }) =>
    req<{ changed: boolean }>("/api/modules/review/resume", jsonBody("POST", body)),
  /** Cards whose text is behind their material. */
  getMaterialChanges: () =>
    req<Record<string, Pick<CardMaterial["counts"], "changed" | "new" | "gone">>>("/api/knowledge/material-changes"),
  getCardMaterial: (cardId: string) =>
    req<CardMaterial>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/material`),
  settleCardMaterial: (cardId: string) =>
    req<CardMaterial>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/material/settle`, { method: "POST" }),
  updateCardText: (cardId: string) =>
    req<{ run_id: string }>(`${MAPPING_API}/cards/${encodeURIComponent(cardId)}/update`, { method: "POST" }),
  listCardVersions: (cardId: string) =>
    req<CardVersion[]>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/versions`),
  restoreCardVersion: (cardId: string, versionId: string) =>
    req<{ body: string }>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/versions/${encodeURIComponent(versionId)}/restore`,
      { method: "POST" }
    ),
  searchKnowledgeTexts: (q: string) =>
    req<KnowledgeTextHit[]>(`/api/knowledge/search?q=${encodeURIComponent(q)}`),
  getKnowledgeCardBody: (cardId: string) =>
    req<{ body: string }>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/body`),
  saveKnowledgeCardBody: (cardId: string, body: string) =>
    req<{ body: string }>(`/api/knowledge/cards/${encodeURIComponent(cardId)}/body`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ body }),
    }),
  createKnowledgeCard: (title: string) =>
    req<KnowledgeGraph & { card_id: string }>("/api/knowledge/cards", jsonBody("POST", { title })),
  renameKnowledgeCard: (cardId: string, title: string, aliases: string[]) =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}`,
      jsonBody("PATCH", { title, aliases })
    ),
  deleteKnowledgeCard: (cardId: string) =>
    req<KnowledgeGraph & { undo_token: string }>(`/api/knowledge/cards/${encodeURIComponent(cardId)}`, {
      method: "DELETE",
    }),
  restoreKnowledgeCard: (undoToken: string) =>
    req<KnowledgeGraph>("/api/knowledge/cards/restore", jsonBody("POST", { undo_token: undoToken })),
  mergeKnowledgeCard: (cardId: string, into: string) =>
    req<KnowledgeGraph>(
      `/api/knowledge/cards/${encodeURIComponent(cardId)}/merge`,
      jsonBody("POST", { into })
    ),
  placeKnowledgeCard: (placement: KnowledgePlacement) =>
    req<KnowledgeGraph & { card_id: string }>(
      "/api/knowledge/placements",
      jsonBody("POST", placement)
    ),
  renameKnowledgeBranch: (branchId: string, title: string) =>
    req<KnowledgeGraph>(
      `/api/knowledge/branches/${encodeURIComponent(branchId)}`,
      jsonBody("PATCH", { title })
    ),
  deleteKnowledgeBranch: (branchId: string) =>
    req<KnowledgeGraph>(`/api/knowledge/branches/${encodeURIComponent(branchId)}`, {
      method: "DELETE",
    }),
  removeFromKnowledgeBranch: (branchId: string, cardId: string) =>
    req<KnowledgeGraph>(
      `/api/knowledge/branches/${encodeURIComponent(branchId)}/cards/${encodeURIComponent(cardId)}`,
      { method: "DELETE" }
    ),
  saveKnowledgePosition: (centerId: string, nodeKey: string, [dx, dy, side]: KnowledgePin) =>
    req<{ saved: boolean }>(
      `/api/knowledge/cards/${encodeURIComponent(centerId)}/positions`,
      jsonBody("PUT", { node_key: nodeKey, dx, dy, side })
    ),
  resetKnowledgePositions: (centerId: string) =>
    req<KnowledgeGraph>(`/api/knowledge/cards/${encodeURIComponent(centerId)}/positions`, {
      method: "DELETE",
    }),
  addKnowledgeSample: () =>
    req<{ created: number }>("/api/knowledge/sample", { method: "POST" }),
  removeKnowledgeSample: () =>
    req<{ deleted: number }>("/api/knowledge/sample", { method: "DELETE" }),
  listFolders: (moduleType: string) =>
    req<FolderItem[]>(`/api/folders?module_type=${encodeURIComponent(moduleType)}`),
  createFolder: (body: { module_type: string; name: string }) =>
    req<FolderItem>("/api/folders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateFolder: (id: string, body: { name?: string; collapsed?: boolean }) =>
    req<FolderItem>(`/api/folders/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteFolder: (id: string) =>
    req<{ deleted: boolean }>(`/api/folders/${encodeURIComponent(id)}`, { method: "DELETE" }),
  reorderFolders: (payload: FolderReorderPayload) =>
    req<{ ok: boolean }>("/api/folders/reorder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // Framework Agent Chat, Sessions & Agents.md
  getAgentTree: (includeArchived = false) =>
    req<SessionTreeModule[]>(`/api/agent/tree?include_archived=${includeArchived ? "true" : "false"}`),
  /** Checks installation and sign-in, which takes about a second. */
  checkChatEngines: () => req<ChatEngineStatus[]>("/api/agent/engines?refresh=true"),
  /** What is known already; the state may be "checking". */
  listChatEngines: () => req<ChatEngineStatus[]>("/api/agent/engines?probe=false"),
  updateChatEngineSettings: (id: string, body: ChatEngineSettings) =>
    req<ChatEngineSettings>(`/api/agent/engines/${encodeURIComponent(id)}/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listAgentSessions: (moduleType: string, workspaceId: string, includeArchived = false) =>
    req<ChatSession[]>(
      `/api/agent/sessions?module_type=${encodeURIComponent(moduleType)}&workspace_id=${encodeURIComponent(
        workspaceId
      )}&include_archived=${includeArchived ? "true" : "false"}`
    ),
  createAgentSession: (body: {
    module_type: string;
    workspace_id: string;
    title?: string;
    model_profile_id?: string;
    engine_id?: string;
    reasoning_effort?: ReasoningEffort | "";
  }) =>
    req<ChatSession>("/api/agent/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateAgentSession: (
    id: string,
    body: {
      title?: string;
      archived?: boolean;
      model_profile_id?: string;
      engine_id?: string;
      reasoning_effort?: ReasoningEffort | "";
    }
  ) =>
    req<ChatSession>(`/api/agent/sessions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  batchAgentSessions: (sessionIds: string[], action: "archive" | "unarchive" | "delete") =>
    req<{ changed: number }>("/api/agent/sessions/batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_ids: sessionIds, action }),
    }),
  listAgentMessages: (sessionId: string) =>
    req<ChatMessage[]>(`/api/agent/sessions/${encodeURIComponent(sessionId)}/messages`),
  approveAgentCommand: (sessionId: string, approvalId: string, approved: boolean) =>
    req<{ ok: boolean }>(`/api/agent/sessions/${encodeURIComponent(sessionId)}/approve-command`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval_id: approvalId, approved }),
    }),
  listActiveAgentRuns: () => req<AgentActiveRun[]>("/api/agent/runs/active"),
  cancelAgentRun: (sessionId: string) =>
    req<{ ok: boolean; cancelled: boolean }>(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/cancel`,
      { method: "POST" }
    ),
  listAgentPresets: (moduleType: string) =>
    req<AgentPresetGoal[]>(`/api/agent/presets?module_type=${encodeURIComponent(moduleType)}`),
  getAgentsMd: (moduleType: string, workspaceId: string) =>
    req<AgentsMdPayload>(
      `/api/agent/agents-md?module_type=${encodeURIComponent(moduleType)}&workspace_id=${encodeURIComponent(
        workspaceId
      )}`
    ),
  saveAgentsMd: (body: { module_type: string; workspace_id: string; content: string }) =>
    req<AgentsMdPayload>("/api/agent/agents-md", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getFolderAgentsMd: (moduleType: string, folderId: string) =>
    req<FolderAgentsMdPayload>(
      `/api/agent/folder-agents-md?module_type=${encodeURIComponent(moduleType)}&folder_id=${encodeURIComponent(
        folderId
      )}`
    ),
  saveFolderAgentsMd: (body: { module_type: string; folder_id: string; content: string }) =>
    req<FolderAgentsMdPayload>("/api/agent/folder-agents-md", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  async streamAgentChat(
    sessionId: string,
    body: {
      message: string;
      model_profile_id: string;
      command_policy: AgentCommandPolicy;
      preset_goal_id?: string;
    },
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const base = await hostBridge.getBackendUrl();
    const res = await fetch(`${base}/api/agent/sessions/${encodeURIComponent(sessionId)}/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
    await consumeAgentSseStream(res, onEvent);
  },
  async resumeAgentStream(
    sessionId: string,
    afterSeq: number,
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const base = await hostBridge.getBackendUrl();
    const res = await fetch(
      `${base}/api/agent/sessions/${encodeURIComponent(sessionId)}/stream?after_seq=${encodeURIComponent(
        String(Math.max(0, afterSeq))
      )}`,
      {
        method: "GET",
        signal,
      }
    );
    await consumeAgentSseStream(res, onEvent);
  },
};
