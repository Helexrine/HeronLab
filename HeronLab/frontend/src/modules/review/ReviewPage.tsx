import React, { useState } from "react";
import { useRememberedScroll } from "../../components/framework/place";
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
  place,
  settings,
  onUpdateSettings,
  onNavigateTab,
  isTabVisible,
  reloadToken,
}) => {
  const { t } = useI18n();
  // A session in progress is not reopened.
  const [view, setView] = useState<View>(() =>
    place.read<string>("view", "home") === "settings" ? { name: "settings" } : { name: "home" }
  );
  const show = (next: View) => {
    setView(next);
    if (next.name !== "session") place.write("view", next.name);
  };
  useRememberedScroll(place, view.name === "session" ? "" : view.name, true);
  const sources = reviewSources((id) => isTabVisible?.(id) ?? true);
  const home = () => show({ name: "home" });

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
      onStart={(only) => show({ name: "session", only })}
      onOpenSettings={() => show({ name: "settings" })}
    />
  );
};
