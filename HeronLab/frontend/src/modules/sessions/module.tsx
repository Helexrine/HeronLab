import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { SessionManagerPage } from "./SessionManagerPage";

const module: HeronTabModule = {
  id: "sessions",
  labelKey: "tab.sessions",
  icon: (
    <TabIcon>
      <path d="M4 4h16v12H8l-4 4V4z" />
      <path d="M8 9h8M8 12h5" />
    </TabIcon>
  ),
  role: "framework",
  navigationMode: "none",
  usesAgentDock: false,
  togglable: false,
  workspaceContainerClass: "container--sessions",
  remembers: ["open", "scope"],
  component: SessionManagerPage,
};

export default module;
