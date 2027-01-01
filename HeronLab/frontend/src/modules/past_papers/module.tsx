import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { PastPapersPage } from "./PastPapersPage";
import { PastPapersSettingsPanel } from "./PastPapersSettingsPanel";
import * as texts from "./locale";

const module: HeronTabModule = {
  id: "past_papers",
  jobKinds: ["past_papers"],
  texts,
  labelKey: "tab.past_papers",
  icon: (
    <TabIcon>
      <path d="M5 3h10l4 4v14H5z" />
      <path d="M9 11h6M9 15h6M9 7h3" />
    </TabIcon>
  ),
  role: "source",
  navigationMode: "directory",
  usesAgentDock: false,
  togglable: true,
  remembers: ["item", "scroll"],
  component: PastPapersPage,
  settingsComponent: PastPapersSettingsPanel,
};

export default module;
