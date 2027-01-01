import { req, jsonBody } from "../../api";
import type { JobRecord, SpeechStatus } from "../../api";
import type { TextMark } from "../../components/framework/MarkedText";
import type { DoubtDecision, TextDoubt } from "../../components/framework/TextDoubtList";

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

const VIDEO_API = "/api/modules/video_notes";
const videoNotesUrl = (id: string, template: string, version: number) =>
  `${VIDEO_API}/workspaces/${id}/notes/${template}/versions/${version}`;

export const videoNotesApi = {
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
};
