import { TabIcon } from "../../components/framework/TabIcon";
import type { HeronTabModule } from "../../moduleRegistry";
import { ReviewPage } from "./ReviewPage";
import { ReviewSettingsPanel } from "./ReviewSettingsPanel";
import * as texts from "./locale";

const module: HeronTabModule = {
  id: "review",
  texts,
  labelKey: "tab.review",
  icon: (
    <TabIcon>
      <path d="M4.5 9a8 8 0 1 1-.5 3" />
      <path d="M4 4v5h5" />
      <path d="M12 8v4l3 2" />
    </TabIcon>
  ),
  role: "tool",
  navigationMode: "none",
  usesAgentDock: false,
  togglable: true,
  attention: {
    textKey: "notice.reviewDue",
    actionKey: "notice.reviewGo",
    opens: "home",
  },
  remembers: ["view", "scroll"],
  component: ReviewPage,
  settingsComponent: ReviewSettingsPanel,
  hostsReview: true,
};

export default module;
