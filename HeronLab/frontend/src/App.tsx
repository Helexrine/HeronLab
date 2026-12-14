import React, { useState } from "react";
import { HERON_TABS } from "./moduleRegistry";

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<string>(HERON_TABS[0].id);
  const current = HERON_TABS.find((t) => t.id === activeTab) || HERON_TABS[0];
  const ActiveComponent = current.component;

  return (
    <div>
      <header className="topbar">
        <span className="topbar-brand">Heron Toolbox</span>
        {HERON_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className={`tab-btn ${tab.id === activeTab ? "active" : ""}`}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </header>
      <main className="container">
        <ActiveComponent />
      </main>
    </div>
  );
};
