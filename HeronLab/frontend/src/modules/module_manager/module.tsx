import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { ModuleManagerPage } from "./ModuleManagerPage";

const module: HeronTabModule = {
  id: "modules",
  labelKey: "tab.modules",
  icon: (
    <TabIcon>
      <rect x="4" y="4" width="6" height="6" />
      <rect x="14" y="4" width="6" height="6" />
      <rect x="4" y="14" width="6" height="6" />
      <rect x="14" y="14" width="6" height="6" />
    </TabIcon>
  ),
  role: "framework",
  navigationMode: "none",
  usesAgentDock: false,
  togglable: false,
  workspaceContainerClass: "container--modules",
  remembers: ["item", "tab"],
  component: ModuleManagerPage,
};

export default module;
