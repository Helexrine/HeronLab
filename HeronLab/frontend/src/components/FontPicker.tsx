import React, { useEffect, useMemo, useRef, useState } from "react";
import { hostBridge } from "../api/hostBridge";
import { useI18n } from "../i18n";
import { formatFontFamily, FontPresetOption } from "../settings/appSettings";

interface FontPickerProps {
  value: string;
  presets: FontPresetOption[];
  onChange: (family: string) => void;
}

export const FontPicker: React.FC<FontPickerProps> = ({ value, presets, onChange }) => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [localExpanded, setLocalExpanded] = useState(false);
  const [loadingLocal, setLoadingLocal] = useState(false);
  const [localFonts, setLocalFonts] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const handleToggleLocal = async () => {
    const next = !localExpanded;
    setLocalExpanded(next);
    if (next && localFonts.length === 0 && !loadingLocal) {
      setLoadingLocal(true);
      try {
        const list = await hostBridge.listSystemFonts();
        setLocalFonts(list);
      } finally {
        setLoadingLocal(false);
      }
    }
  };

  const filteredLocal = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return localFonts;
    return localFonts.filter((name) => name.toLowerCase().includes(q));
  }, [localFonts, query]);

  const activePreset = presets.find((p) => p.value === value);
  const displayLabel = activePreset ? activePreset.label : value;

  return (
    <div className="font-picker" ref={rootRef}>
      <button
        type="button"
        className="font-picker-trigger"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <span
          className="font-picker-trigger-label"
          style={{ fontFamily: formatFontFamily(value) }}
          title={displayLabel}
        >
          {displayLabel}
        </span>
        <span aria-hidden="true">{open ? "▲" : "▼"}</span>
      </button>

      {open && (
        <div className="font-picker-popover" role="listbox">
          <div className="font-picker-section-header">{t("fontPicker.presets")}</div>
          <div className="font-picker-preset-list">
            {presets.map((p) => (
              <button
                key={p.value}
                type="button"
                className={`font-picker-option ${p.value === value ? "active" : ""}`}
                style={{ fontFamily: formatFontFamily(p.value) }}
                onClick={() => {
                  onChange(p.value);
                  setOpen(false);
                }}
              >
                {p.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            className="font-picker-local-toggle"
            onClick={handleToggleLocal}
            aria-expanded={localExpanded}
          >
            <span>{t("fontPicker.localToggle")}</span>
            <span>{localExpanded ? "▲" : "▼"}</span>
          </button>

          {localExpanded && (
            <>
              <div className="font-picker-local-list">
                {loadingLocal ? (
                  <div className="font-picker-empty">{t("fontPicker.loading")}</div>
                ) : filteredLocal.length === 0 ? (
                  <div className="font-picker-empty">{t("fontPicker.empty")}</div>
                ) : (
                  filteredLocal.map((fontName) => (
                    <button
                      key={fontName}
                      type="button"
                      className={`font-picker-option ${fontName === value ? "active" : ""}`}
                      style={{ fontFamily: formatFontFamily(fontName) }}
                      onClick={() => {
                        onChange(fontName);
                        setOpen(false);
                      }}
                    >
                      {fontName}
                    </button>
                  ))
                )}
              </div>
              <div className="font-picker-search-wrap">
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={t("fontPicker.searchPlaceholder")}
                  autoFocus
                />
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
};
