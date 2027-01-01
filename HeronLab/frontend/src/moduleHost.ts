/**
 * What a separately installed module may use of the application (``ADR-009``). Its own build
 * leaves these imports out and takes them from here, so that both share one React and one set
 * of components. Adding a file is fine at any time; removing one, or changing what it offers in
 * a way that breaks a module, needs a new ``HOST_API`` in ``backend/core/module_package.py``.
 */
import * as react from "react";
import * as reactJsx from "react/jsx-runtime";
import * as reactDom from "react-dom";
import * as api from "./api";
import * as hostBridge from "./api/hostBridge";
import * as chemStructureViewer from "./components/ChemStructureViewer";
import * as confirmModal from "./components/ConfirmModal";
import * as coverageProgress from "./components/CoverageProgress";
import * as customSelect from "./components/CustomSelect";
import * as filePickerInput from "./components/FilePickerInput";
import * as doubtWords from "./components/framework/doubtWords";
import * as engineOptions from "./components/framework/EngineOptions";
import * as gridNavigator from "./components/framework/GridNavigator";
import * as icons from "./components/framework/icons";
import * as importDialog from "./components/framework/import/ImportDialog";
import * as importSourcesSettings from "./components/framework/import/ImportSourcesSettings";
import * as mcpImport from "./components/framework/import/McpImport";
import * as jobBanner from "./components/framework/JobBanner";
import * as itemMap from "./components/framework/map/ItemMap";
import * as itemMenu from "./components/framework/map/ItemMenu";
import * as itemOutline from "./components/framework/map/ItemOutline";
import * as mapLayout from "./components/framework/map/mapLayout";
import * as search from "./components/framework/map/search";
import * as useItemDrag from "./components/framework/map/useItemDrag";
import * as attentionView from "./components/framework/mapping/AttentionView";
import * as mappingReview from "./components/framework/mapping/MappingReview";
import * as targetSidebar from "./components/framework/mapping/TargetSidebar";
import * as markedText from "./components/framework/MarkedText";
import * as mapButtons from "./components/framework/materials/MapButtons";
import * as materialPicker from "./components/framework/materials/MaterialPicker";
import * as useMaterialModules from "./components/framework/materials/useMaterialModules";
import * as useMaterialSources from "./components/framework/materials/useMaterialSources";
import * as moduleSettingsButton from "./components/framework/ModuleSettingsButton";
import * as pageHeader from "./components/framework/PageHeader";
import * as place from "./components/framework/place";
import * as resizeCorner from "./components/framework/ResizeCorner";
import * as sidebarFrame from "./components/framework/SidebarFrame";
import * as sidebarRow from "./components/framework/SidebarRow";
import * as sidecarPageCard from "./components/framework/SidecarPageCard";
import * as snapBoard from "./components/framework/SnapBoard";
import * as tabIcon from "./components/framework/TabIcon";
import * as textDoubtList from "./components/framework/TextDoubtList";
import * as undo from "./components/framework/undo";
import * as useDragPick from "./components/framework/useDragPick";
import * as useGuardedConfirm from "./components/framework/useGuardedConfirm";
import * as zoomPane from "./components/framework/ZoomPane";
import * as localPathField from "./components/LocalPathField";
import * as mappingText from "./components/mappingText";
import * as markdownReader from "./components/MarkdownReader";
import * as modalDialog from "./components/ModalDialog";
import * as pageImage from "./components/PageImage";
import * as renameModal from "./components/RenameModal";
import * as speechPanel from "./components/SpeechPanel";
import * as taskProgressCenter from "./components/TaskProgressCenter";
import * as textModels from "./components/textModels";
import * as titleCreateForm from "./components/TitleCreateForm";
import * as i18n from "./i18n";
import * as moduleRegistry from "./moduleRegistry";
import * as appSettings from "./settings/appSettings";
import * as chemRenderer from "./utils/chemRenderer";

const SHARED = {
  react,
  "react/jsx-runtime": reactJsx,
  "react-dom": reactDom,
  api,
  "api/hostBridge": hostBridge,
  "components/ChemStructureViewer": chemStructureViewer,
  "components/ConfirmModal": confirmModal,
  "components/CoverageProgress": coverageProgress,
  "components/CustomSelect": customSelect,
  "components/FilePickerInput": filePickerInput,
  "components/framework/doubtWords": doubtWords,
  "components/framework/EngineOptions": engineOptions,
  "components/framework/GridNavigator": gridNavigator,
  "components/framework/icons": icons,
  "components/framework/import/ImportDialog": importDialog,
  "components/framework/import/ImportSourcesSettings": importSourcesSettings,
  "components/framework/import/McpImport": mcpImport,
  "components/framework/JobBanner": jobBanner,
  "components/framework/map/ItemMap": itemMap,
  "components/framework/map/ItemMenu": itemMenu,
  "components/framework/map/ItemOutline": itemOutline,
  "components/framework/map/mapLayout": mapLayout,
  "components/framework/map/search": search,
  "components/framework/map/useItemDrag": useItemDrag,
  "components/framework/mapping/AttentionView": attentionView,
  "components/framework/mapping/MappingReview": mappingReview,
  "components/framework/mapping/TargetSidebar": targetSidebar,
  "components/framework/MarkedText": markedText,
  "components/framework/materials/MapButtons": mapButtons,
  "components/framework/materials/MaterialPicker": materialPicker,
  "components/framework/materials/useMaterialModules": useMaterialModules,
  "components/framework/materials/useMaterialSources": useMaterialSources,
  "components/framework/ModuleSettingsButton": moduleSettingsButton,
  "components/framework/PageHeader": pageHeader,
  "components/framework/place": place,
  "components/framework/ResizeCorner": resizeCorner,
  "components/framework/SidebarFrame": sidebarFrame,
  "components/framework/SidebarRow": sidebarRow,
  "components/framework/SidecarPageCard": sidecarPageCard,
  "components/framework/SnapBoard": snapBoard,
  "components/framework/TabIcon": tabIcon,
  "components/framework/TextDoubtList": textDoubtList,
  "components/framework/undo": undo,
  "components/framework/useDragPick": useDragPick,
  "components/framework/useGuardedConfirm": useGuardedConfirm,
  "components/framework/ZoomPane": zoomPane,
  "components/LocalPathField": localPathField,
  "components/mappingText": mappingText,
  "components/MarkdownReader": markdownReader,
  "components/ModalDialog": modalDialog,
  "components/PageImage": pageImage,
  "components/RenameModal": renameModal,
  "components/SpeechPanel": speechPanel,
  "components/TaskProgressCenter": taskProgressCenter,
  "components/textModels": textModels,
  "components/TitleCreateForm": titleCreateForm,
  i18n,
  moduleRegistry,
  "settings/appSettings": appSettings,
  "utils/chemRenderer": chemRenderer,
};

export function offerToModules(): void {
  (globalThis as Record<string, unknown>).__heronHost = SHARED;
}
