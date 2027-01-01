import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { VideoNotesPage } from "./VideoNotesPage";
import { VideoNotesSettingsPanel } from "./VideoNotesSettings";
import * as texts from "./locale";

const module: HeronTabModule = {
  id: "video_notes",
  jobKinds: ["video_notes_"],
  texts,
  labelKey: "tab.video_notes",
  icon: (
    <TabIcon>
      <rect x="3" y="4" width="18" height="12" />
      <path d="M10 7.5v5l4.5-2.5z" fill="currentColor" stroke="none" />
      <path d="M3 20h12" />
    </TabIcon>
  ),
  role: "source",
  navigationMode: "directory",
  usesAgentDock: true,
  togglable: true,
  remembers: ["item", "tab", "scroll"],
  hasArchive: true,
  component: VideoNotesPage,
  settingsComponent: VideoNotesSettingsPanel,
};

export default module;
