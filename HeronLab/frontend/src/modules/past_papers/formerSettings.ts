import { pastPapersApi, type QuestionBankSettings } from "./api";

/** The models used to be kept in this window's storage; the first visit moves them to the module settings. */
export async function takeFormerSettings(): Promise<void> {
  const former: Partial<QuestionBankSettings> = {};
  const keys = { ocr_profile: "heron.papers.engine", check_model: "heron.papers.checkModel" } as const;
  try {
    for (const field of ["ocr_profile", "check_model"] as const) {
      const saved = window.localStorage.getItem(keys[field]);
      if (saved) former[field] = String(JSON.parse(saved));
    }
  } catch {
    return;
  }
  if (Object.keys(former).length === 0) return;
  try {
    await pastPapersApi.saveQuestionBankSettings(former);
    Object.values(keys).forEach((key) => window.localStorage.removeItem(key));
  } catch {
    /* tried again next time */
  }
}
