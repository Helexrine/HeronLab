import type React from "react";
import type { FolderItem } from "../../api";
import type { WorkspaceSortMode } from "../../settings/appSettings";

export interface ActiveWorkspaceRef {
  moduleType: string;
  workspaceId: string;
  workspaceTitle: string;
  folderId?: string;
  uiContext?: Record<string, unknown>;
}

/** Material another page asks to map: the picker opens at it. */
export interface StartMapping {
  module: string;
  kind: string;
  containerId: string;
  unitKeys: string[];
}

/** What every navigation view needs to know about one item. */
export interface NavigationItem {
  id: string;
  title: string;
  folderId: string;
  sortOrder: number;
  badgeText?: string;
  badgeClass?: string;
}

/** What a module hands to a navigation view, whichever view it uses. */
export interface NavigationRegistration<T extends NavigationItem = NavigationItem> {
  moduleType: string;
  title: string;
  items: T[];
  folders: FolderItem[];
  activeId: string;
  emptyText: string;
  onSelect: (id: string) => void;
  onCreateItemClick?: () => void;
  createItemTitle?: string;
  createFormNode?: React.ReactNode;
  onFoldersChanged: () => void | Promise<void>;
}

export interface DirectoryItem extends NavigationItem {
  subtitle?: string;
  tooltip?: string;
  updatedAt?: string;
}

export interface DirectorySidebarRegistration extends NavigationRegistration<DirectoryItem> {
  sortMode?: WorkspaceSortMode;
  onSortModeChange?: (mode: WorkspaceSortMode) => void;
  disableHoverExpand?: boolean;
}

export interface SnapBlockDef {
  id: string;
  render: () => React.ReactNode;
}

/** A column of a split row: one block, or several from top to bottom. */
export type SnapColumnSpec = string | Array<string | { id: string; size: number }>;

export type SnapRow =
  | { type: "full"; id: string }
  | {
      type: "split";
      left: SnapColumnSpec;
      right: SnapColumnSpec;
      /** Width of the left column as a fraction of the row; half by default. */
      leftShare?: number;
    };
