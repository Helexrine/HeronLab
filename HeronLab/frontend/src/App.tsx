import React, { useState } from "react";
import { HERON_TABS } from "./moduleRegistry";

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<string>(HERON_TABS[0].id);
  const current = HERON_TABS.find((t) => t.id === activeTab) || HERON_TABS[0];
  const ActiveComponent = current.component;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <span className="brand-mark-inner" />
            </span>
            <div>
              <div className="brand-title">HeronLab</div>
              <div className="brand-sub">Learning Toolbox</div>
            </div>
          </div>
          <nav className="topbar-nav" aria-label="Primary">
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
          </nav>
        </div>
      </header>
      <main className="container">
        <ActiveComponent />
      </main>
    </div>
  );
};
