import React from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";
import { App } from "./App";
import { applyFontsToRoot, applyThemeToRoot, loadAppSettings } from "./settings/appSettings";

const initial = loadAppSettings();
applyThemeToRoot(initial.theme);
applyFontsToRoot(initial.fonts, initial.language);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
