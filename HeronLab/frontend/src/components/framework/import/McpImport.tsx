import React, { useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import { useI18n } from "../../../i18n";
import { ImportStep } from "./ImportDialog";

/** How an AI tool outside the app is set up to hand content in, and below it what came in. */
export const McpImport: React.FC<{
  module: string;
  /** What the AI can do then, and what not. */
  intro: string;
  /** Called when the user is back from the AI tool. */
  onReturn: () => void;
  /** What came in lately. */
  children?: React.ReactNode;
}> = ({ module, intro, onReturn, children }) => {
  const { t } = useI18n();
  const [config, setConfig] = useState("");
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .getMcpConfig(module)
      .then((data) => setConfig(JSON.stringify(data, null, 2)))
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [module]);

  const onReturnRef = useRef(onReturn);
  onReturnRef.current = onReturn;
  useEffect(() => {
    const back = () => onReturnRef.current();
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(config);
      setCopied(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <ImportStep
      step={1}
      footer={
        <button type="button" className="primary" disabled={!config} onClick={() => void copy()}>
          {t(copied ? "import.mcpCopied" : "import.mcpCopy")}
        </button>
      }
    >
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <p className="muted">{intro}</p>
      <pre className="import-code">{config}</pre>
      <p className="muted">{t("import.mcpHint")}</p>
      {children}
    </ImportStep>
  );
};
