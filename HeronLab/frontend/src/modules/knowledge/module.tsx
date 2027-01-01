import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { KnowledgePage } from "./KnowledgePage";
import { KnowledgeReviewFace } from "./KnowledgeReviewFace";
import { KnowledgeSettingsPanel } from "./KnowledgeSettingsPanel";
import * as texts from "./locale";

const module: HeronTabModule = {
  id: "knowledge",
  jobKinds: ["kg_"],
  texts,
  labelKey: "tab.knowledge",
  icon: (
    <TabIcon>
      <rect x="3" y="9" width="6" height="6" />
      <rect x="15" y="3" width="6" height="6" />
      <rect x="15" y="15" width="6" height="6" />
      <path d="M9 12h3M15 6h-3v12h3" />
    </TabIcon>
  ),
  role: "target",
  navigationMode: "none",
  usesAgentDock: true,
  togglable: true,
  hasArchive: true,
  workspaceContainerClass: "container--knowledge",
  remembers: ["item", "view", "run", "step", "card"],
  component: KnowledgePage,
  settingsComponent: KnowledgeSettingsPanel,
  reviewFace: KnowledgeReviewFace,
};

export default module;
