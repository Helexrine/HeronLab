import type { JobRecord } from "../../api";
import type { Translate, TranslationKey } from "../../i18n";

/** Messages of the backend, which are English, and the text to show for them. */
const MESSAGES: [RegExp, TranslationKey][] = [
  [/Missing in .+: speech-api\./, "video.error.speechApi"],
  [/sound of a local video is not sent to (.+) unasked/, "video.error.upload"],
  [/Missing in (.+): (.+?)\. Install/, "video.error.tools"],
  [/File not found: (.+)/, "video.error.file"],
  [/Only Bilibili and YouTube links/, "video.error.link"],
  [/Live streams are not supported/, "video.error.live"],
  [/This link has no matching video/, "video.error.part"],
  [/Could not read the video: ([\s\S]*)/, "video.error.probe"],
  [/Audio download failed: ([\s\S]*)/, "video.error.download"],
  [/Could not extract audio: ([\s\S]*)/, "video.error.audio"],
  [/No speech was found/, "video.error.silent"],
  [/Transcription failed: ([\s\S]*)/, "video.error.asr"],
  [/The (?:part at (\S+)|summary) still failed the checks after a repair: ([\s\S]*)/, "video.error.checks"],
  [/Nothing was left of this video/, "video.error.empty"],
  [/Choose a model first/, "video.error.model"],
  [/already running for this video|Stop the running task/, "video.error.busy"],
  [/no longer in this paragraph/, "video.error.changed"],
  [/list of note versions is damaged/, "video.error.index"],
  [/No usable GPU was found/, "video.warn.cpu"],
  [/GPU failed, continuing on the CPU/, "video.warn.cpu"],
  [/subtitle track was empty/, "video.warn.emptySubtitle"],
  [/Subtitle download failed: ([\s\S]*)/, "video.warn.subtitle"],
  [/^Downloading subtitles/, "video.step.subtitle"],
  [/^Downloading audio/, "video.step.download"],
  [/^Extracting audio/, "video.step.audio"],
  [/^Loading the Whisper model/, "video.step.model"],
  [/^Waiting for another transcription/, "video.step.wait"],
  [/^Transcribing/, "video.step.asr"],
  [/^Writing notes ?(.*)/, "video.step.notes"],
];

export function localize(message: string, t: Translate): string {
  for (const [pattern, key] of MESSAGES) {
    const match = pattern.exec(message);
    if (match) return t(key, { a: (match[1] ?? "").trim(), b: (match[2] ?? "").trim() });
  }
  return message;
}

export const errorText = (err: unknown, t: Translate): string =>
  localize(err instanceof Error ? err.message : String(err), t);

export const localizeJobs = (jobs: JobRecord[], t: Translate): JobRecord[] =>
  jobs.map((job) => ({
    ...job,
    message: localize(job.message, t),
    error: job.error ? localize(job.error, t) : job.error,
  }));

export function formatTime(seconds: number): string {
  const s = Math.floor(seconds);
  const [h, m, rest] = [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60];
  const pad = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(rest)}` : `${m}:${pad(rest)}`;
}

/** Bilibili and YouTube both start at `t=<seconds>`. */
export function timedUrl(url: string, seconds: number): string {
  const target = new URL(url);
  target.searchParams.set("t", String(Math.floor(seconds)));
  return target.toString();
}
