import type React from "react";
import type { FolderItem } from "../../api";
import type { WorkspaceSortMode } from "../../settings/appSettings";

export interface ActiveWorkspaceRef {
  moduleType: string;
  workspaceId: string;
  workspaceTitle: string;
  folderId?: string;
}

export interface DirectoryItem {
  id: string;
  title: string;
  subtitle?: string;
  badgeText?: string;
  badgeClass?: string;
  folderId: string;
  sortOrder: number;
  tooltip?: string;
  updatedAt?: string;
}

export interface DirectorySidebarRegistration {
  moduleType: string;
  title: string;
  items: DirectoryItem[];
  folders: FolderItem[];
  activeId: string;
  emptyText: string;
  sortMode?: WorkspaceSortMode;
  onSortModeChange?: (mode: WorkspaceSortMode) => void;
  onSelect: (id: string) => void;
  onCreateItemClick?: () => void;
  createItemTitle?: string;
  createFormNode?: React.ReactNode;
  disableHoverExpand?: boolean;
  onFoldersChanged: () => void | Promise<void>;
}

export interface SnapBlockDef {
  id: string;
  render: () => React.ReactNode;
}

export type SnapRow =
  | { type: "full"; id: string }
  | { type: "split"; left: string; right: string };
