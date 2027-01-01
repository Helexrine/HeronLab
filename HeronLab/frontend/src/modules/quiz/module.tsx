import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { QuizReviewFace } from "./QuizReviewFace";
import { QuizSettingsPanel } from "./QuizSettingsPanel";
import { QuizToolPage } from "./QuizToolPage";
import * as texts from "./locale";

const module: HeronTabModule = {
  id: "quiz",
  jobKinds: ["quiz_"],
  texts,
  labelKey: "tab.quiz",
  icon: (
    <TabIcon>
      <rect x="4" y="4" width="16" height="16" />
      <path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.9.4-1.5 1-1.5 2" />
      <circle cx="11.5" cy="17" r="0.8" fill="currentColor" stroke="none" />
    </TabIcon>
  ),
  role: "tool",
  navigationMode: "grid",
  usesAgentDock: true,
  togglable: true,
  remembers: ["item", "view", "scroll"],
  hasArchive: true,
  component: QuizToolPage,
  settingsComponent: QuizSettingsPanel,
  reviewFace: QuizReviewFace,
};

export default module;
