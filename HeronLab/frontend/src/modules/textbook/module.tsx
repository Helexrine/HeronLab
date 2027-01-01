import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { TextbookSettingsPanel } from "./TextbookSettingsPanel";
import { TextbookToolPage } from "./TextbookToolPage";
import * as texts from "./locale";

const module: HeronTabModule = {
  id: "textbook",
  jobKinds: ["book_ingest", "chapter_refine", "item_extract"],
  texts,
  labelKey: "tab.textbook",
  icon: (
    <TabIcon>
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v18H6.5A2.5 2.5 0 0 1 4 18.5z" />
      <path d="M4 18.5A2.5 2.5 0 0 1 6.5 16H20" />
      <path d="M9 8h7" />
    </TabIcon>
  ),
  role: "source",
  navigationMode: "directory",
  usesAgentDock: true,
  togglable: true,
  remembers: ["item", "mode", "chapter", "scroll"],
  hasArchive: true,
  component: TextbookToolPage,
  settingsComponent: TextbookSettingsPanel,
};

export default module;
