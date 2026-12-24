import React, { useEffect, useState } from "react";
import { useRememberedScroll } from "../../components/framework/place";
import { PageHeader } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { ReviewHome } from "./ReviewHome";
import { ReviewManage } from "./ReviewManage";
import { ReviewSession } from "./ReviewSession";
import { ReviewSettingsPanel } from "./ReviewSettingsPanel";
import { reviewSources } from "./reviewSources";
import "./review.css";

type View =
  | { name: "home" }
  | { name: "settings" }
  | { name: "manage" }
  | { name: "session"; only?: { module: string; group: string } };

const ReviewTabs: React.FC<{ current: string; onShow: (name: "home" | "manage") => void }> = ({
  current,
  onShow,
}) => {
  const { t } = useI18n();
  return (
    <div className="rv-views" role="group" aria-label={t("review.tabs.label")}>
      {(["home", "manage"] as const).map((name) => (
        <button
          key={name}
          type="button"
          className={current === name ? "primary" : ""}
          aria-pressed={current === name}
          onClick={() => current !== name && onShow(name)}
        >
          {t(`review.tabs.${name}`)}
        </button>
      ))}
    </div>
  );
};

export const ReviewPage: React.FC<HeronModuleProps> = ({
  place,
  settings,
  onUpdateSettings,
  onNavigateTab,
  isTabVisible,
  reloadToken,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { t } = useI18n();
  // A session in progress is not reopened.
  const [view, setView] = useState<View>(() => {
    const saved = place.read<string>("view", "home");
    return saved === "settings" || saved === "manage" ? { name: saved } : { name: "home" };
  });
  const show = (next: View) => {
    setView(next);
    if (next.name !== "session") place.write("view", next.name);
  };
  useRememberedScroll(place, view.name === "session" ? "" : view.name, true);
  // The "go and review" of a message leads to today's page. A round under way stays.
  useEffect(() => {
    if (initialWorkspaceId !== "home") return;
    if (view.name !== "session") show({ name: "home" });
    onConsumeInitialWorkspace?.();
  }, [initialWorkspaceId]);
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

  const openSource = (moduleId: string, itemId: string) =>
    onNavigateTab?.(moduleId, `item:${itemId}`);
  const tabs = <ReviewTabs current={view.name} onShow={(name) => show({ name })} />;

  if (view.name === "manage") {
    return (
      <ReviewManage
        sources={sources}
        tabs={tabs}
        reloadToken={reloadToken}
        onOpenSource={openSource}
      />
    );
  }

  return (
    <ReviewHome
      tabs={tabs}
      sources={sources}
      reloadToken={reloadToken}
      onStart={(only) => show({ name: "session", only })}
      onOpenSettings={() => show({ name: "settings" })}
    />
  );
};
