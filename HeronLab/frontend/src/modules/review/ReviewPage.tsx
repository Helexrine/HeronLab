import React, { useState } from "react";
import { PageHeader } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { ReviewHome } from "./ReviewHome";
import { ReviewSession } from "./ReviewSession";
import { ReviewSettingsPanel } from "./ReviewSettingsPanel";
import { reviewSources } from "./reviewSources";
import "./review.css";

type View =
  | { name: "home" }
  | { name: "settings" }
  | { name: "session"; only?: { module: string; group: string } };

export const ReviewPage: React.FC<HeronModuleProps> = ({
  settings,
  onUpdateSettings,
  onNavigateTab,
  isTabVisible,
  reloadToken,
}) => {
  const { t } = useI18n();
  const [view, setView] = useState<View>({ name: "home" });
  const sources = reviewSources((id) => isTabVisible?.(id) ?? true);
  const home = () => setView({ name: "home" });

  if (view.name === "session") {
    return (
      <ReviewSession
        sources={sources}
        only={view.only}
        shortcuts={settings.reviewShortcuts}
        onExit={home}
        onOpenSource={(moduleId, itemId) => onNavigateTab?.(moduleId, `item:${itemId}`)}
      />
    );
  }

  if (view.name === "settings") {
    return (
      <>
        <PageHeader
          title={t("review.settings.title")}
          meta={[t("review.settings.subtitle")]}
          back={{ label: t("review.session.back"), onClick: home }}
        />
        <ReviewSettingsPanel settings={settings} onUpdateSettings={onUpdateSettings} />
      </>
    );
  }

  return (
    <ReviewHome
      sources={sources}
      reloadToken={reloadToken}
      onStart={(only) => setView({ name: "session", only })}
      onOpenSettings={() => setView({ name: "settings" })}
    />
  );
};
