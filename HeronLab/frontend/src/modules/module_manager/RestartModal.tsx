import React from "react";
import { hostBridge } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";

/** After a change to the installed modules, which takes effect when the application restarts. */
export const RestartModal: React.FC<{
  open: boolean;
  onClose: () => void;
  onError: (message: string) => void;
}> = ({ open, onClose, onError }) => {
  const { t } = useI18n();
  if (!hostBridge.isDesktop()) {
    return (
      <ModalDialog
        open={open}
        title={t("modules.install.restart.title")}
        className="modal-dialog--narrow"
        onClose={onClose}
        footer={
          <button type="button" className="primary" onClick={onClose}>
            {t("common.confirm")}
          </button>
        }
      >
        {t("modules.install.restart.byHand")}
      </ModalDialog>
    );
  }
  return (
    <ConfirmModal
      open={open}
      title={t("modules.install.restart.title")}
      message={t("modules.install.restart.ask")}
      confirmLabel={t("modules.install.restart.now")}
      cancelLabel={t("modules.install.restart.later")}
      danger={false}
      onConfirm={() => {
        onClose();
        hostBridge.restart().catch((err: unknown) => onError(err instanceof Error ? err.message : String(err)));
      }}
      onCancel={onClose}
    />
  );
};
