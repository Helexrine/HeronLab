// Typed API client barrel for Heron backend (modules live in ./api/*).
export { RequestError } from "./api/client";
export * from "./api/global";
export * from "./api/agent";
export * from "./api/modules";
export * from "./api/textbook";
export * from "./api/syllabus";
export * from "./api/quiz";
export * from "./api/review";
export * from "./api/pastPapers";
export * from "./api/videoNotes";
export * from "./api/knowledge";

import { globalApi } from "./api/global";
import { agentApi } from "./api/agent";
import { modulesApi } from "./api/modules";
import { textbookApi } from "./api/textbook";
import { syllabusApi } from "./api/syllabus";
import { quizApi } from "./api/quiz";
import { reviewApi } from "./api/review";
import { pastPapersApi } from "./api/pastPapers";
import { videoNotesApi } from "./api/videoNotes";
import { knowledgeApi } from "./api/knowledge";

export const api = {
  ...globalApi,
  ...agentApi,
  ...modulesApi,
  ...textbookApi,
  ...syllabusApi,
  ...quizApi,
  ...reviewApi,
  ...pastPapersApi,
  ...videoNotesApi,
  ...knowledgeApi,
};
