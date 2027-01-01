import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { SyllabusSettingsPanel } from "./SyllabusSettingsPanel";
import { SyllabusToolPage } from "./SyllabusToolPage";
import * as texts from "./locale";

const module: HeronTabModule = {
  id: "syllabus",
  jobKinds: ["syllabus_"],
  texts,
  labelKey: "tab.syllabus",
  icon: (
    <TabIcon>
      <path d="M9 5H5v14h14V5h-4" />
      <rect x="9" y="3" width="6" height="4" />
      <path d="M9 12h6M9 16h4" />
    </TabIcon>
  ),
  role: "target",
  navigationMode: "directory",
  usesAgentDock: true,
  togglable: true,
  remembers: ["item", "mode", "browseTab", "resultTab", "mapCenter", "scroll"],
  hasArchive: true,
  component: SyllabusToolPage,
  settingsComponent: SyllabusSettingsPanel,
};

export default module;
