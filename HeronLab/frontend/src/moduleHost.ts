/**
 * What a separately installed module may use of the application (``ADR-009``). Its own build
 * leaves these imports out and takes them from here, so that both share one React and one set
 * of components. Adding a file is fine at any time; removing one, or changing what it offers in
 * a way that breaks a module, needs a new ``HOST_API`` in ``backend/core/installed_modules.py``.
 */
import * as react from "react";
import * as reactJsx from "react/jsx-runtime";
import * as reactDom from "react-dom";
import * as api from "./api";
import * as hostBridge from "./api/hostBridge";
import * as confirmModal from "./components/ConfirmModal";
import * as customSelect from "./components/CustomSelect";
import * as filePickerInput from "./components/FilePickerInput";
import * as markdownReader from "./components/MarkdownReader";
import * as modalDialog from "./components/ModalDialog";
import * as renameModal from "./components/RenameModal";
import * as speechPanel from "./components/SpeechPanel";
import * as taskProgressCenter from "./components/TaskProgressCenter";
import * as engineOptions from "./components/framework/EngineOptions";
import * as jobBanner from "./components/framework/JobBanner";
import * as markedText from "./components/framework/MarkedText";
import * as pageHeader from "./components/framework/PageHeader";
import * as tabIcon from "./components/framework/TabIcon";
import * as textDoubtList from "./components/framework/TextDoubtList";
import * as place from "./components/framework/place";
import * as textModels from "./components/textModels";
import * as i18n from "./i18n";

const SHARED = {
  react,
  "react/jsx-runtime": reactJsx,
  "react-dom": reactDom,
  api,
  "api/hostBridge": hostBridge,
  "components/ConfirmModal": confirmModal,
  "components/CustomSelect": customSelect,
  "components/FilePickerInput": filePickerInput,
  "components/MarkdownReader": markdownReader,
  "components/ModalDialog": modalDialog,
  "components/RenameModal": renameModal,
  "components/SpeechPanel": speechPanel,
  "components/TaskProgressCenter": taskProgressCenter,
  "components/framework/EngineOptions": engineOptions,
  "components/framework/JobBanner": jobBanner,
  "components/framework/MarkedText": markedText,
  "components/framework/PageHeader": pageHeader,
  "components/framework/TabIcon": tabIcon,
  "components/framework/TextDoubtList": textDoubtList,
  "components/framework/place": place,
  "components/textModels": textModels,
  i18n,
};

export function offerToModules(): void {
  (globalThis as Record<string, unknown>).__heronHost = SHARED;
}
