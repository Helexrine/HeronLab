import React from "react";
import "./switch.css";

/** An on/off switch that takes effect at once. */
export const Switch: React.FC<{
  checked: boolean;
  /** What is switched, for screen readers. */
  label: string;
  /** Shown beside the switch. */
  text?: string;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}> = ({ checked, label, text, disabled = false, onChange }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label}
    disabled={disabled}
    className={`switch${checked ? " is-on" : ""}`}
    onClick={(e) => {
      e.stopPropagation();
      onChange(!checked);
    }}
  >
    <span className="switch-track" aria-hidden="true">
      <span className="switch-thumb" />
    </span>
    {text && <span className="switch-label">{text}</span>}
  </button>
);
