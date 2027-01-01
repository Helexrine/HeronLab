import React from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";
import { App } from "./App";
import { loadInstalledModules } from "./installedModules";
import { closeSplash, waitForBackend } from "./splash";
import { applyFontsToRoot, applyThemeToRoot, loadAppSettings } from "./settings/appSettings";

const initial = loadAppSettings();
applyThemeToRoot(initial.theme);
applyFontsToRoot(initial.fonts, initial.language);

void waitForBackend(initial.language)
  .then(loadInstalledModules)
  .then(() => {
    ReactDOM.createRoot(document.getElementById("root")!).render(
      <React.StrictMode>
        <App />
      </React.StrictMode>
    );
    closeSplash();
  });
