import React from "react";
import { TextbookToolPage } from "./modules/textbook/TextbookToolPage";
import { GlobalSettingsPage } from "./pages/GlobalSettingsPage";

export interface HeronTabModule {
  id: string;
  label: string;
  component: React.FC;
}

// Pluggable frontend Tab registry: future modules (Video Notes, Past Papers, Knowledge Hub) register here.
export const HERON_TABS: HeronTabModule[] = [
  {
    id: "textbook",
    label: "Textbook Deconstruction",
    component: TextbookToolPage,
  },
  {
    id: "global_settings",
    label: "Global Settings",
    component: GlobalSettingsPage,
  },
];
