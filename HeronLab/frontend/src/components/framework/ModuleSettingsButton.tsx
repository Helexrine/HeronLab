import React, { useEffect, useState } from "react";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";

export interface ModuleSettingsButtonProps extends HeronModuleSettingsProps {
  /** Heading of the window. */
  title: string;
  /** The same panel the module manager shows under the module's settings. */
  panel: React.FC<HeronModuleSettingsProps>;
}

/** "Settings" on a module's own page, opening the module settings in a window. */
export const ModuleSettingsButton: React.FC<ModuleSettingsButtonProps> = ({
  title,
  panel: Panel,
  ...props
}) => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        {t("nav.settings")}
      </button>
      {open && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={title}
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setOpen(false);
          }}
        >
          <div className="modal-dialog">
            <div className="modal-header">
              <span className="modal-title-badge">{title}</span>
              <button
                type="button"
                className="modal-close-btn"
                aria-label={t("common.close")}
                onClick={() => setOpen(false)}
              >
                ×
              </button>
            </div>
            <div className="modal-body">
              <Panel {...props} />
            </div>
          </div>
        </div>
      )}
    </>
  );
};
