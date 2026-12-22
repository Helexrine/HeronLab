import React from "react";
import "./SidebarList.css";

interface SidebarViewSwitchProps<T extends string> {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
}

/** Switches a sidebar's list between two ways of showing it. */
export function SidebarViewSwitch<T extends string>({
  label,
  value,
  options,
  onChange,
}: SidebarViewSwitchProps<T>): React.ReactElement {
  return (
    <div className="side-view-switch" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          className={option.value === value ? "active" : ""}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
