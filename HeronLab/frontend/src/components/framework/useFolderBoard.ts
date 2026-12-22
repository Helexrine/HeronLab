import { useCallback, useMemo, useState } from "react";
import { api, type FolderItem } from "../../api";
import type { NavigationItem } from "./types";

export type DropPosition = "before" | "after";

export interface FolderBoardOptions<T extends NavigationItem> {
  moduleType: string;
  folders: FolderItem[];
  items: T[];
  /** Display order; defaults to the stored manual order. */
  compareItems?: (a: T, b: T) => number;
  /** Reloads folders and items after a change was stored. */
  onChanged: () => void | Promise<void>;
}

interface Placement {
  folderOrder: Map<string, number>;
  itemPlaces: Map<string, { folderId: string; sortOrder: number }>;
}

const byManualOrder = (a: NavigationItem, b: NavigationItem) => a.sortOrder - b.sortOrder;

/** Puts `moved` next to the anchor, or at the end when there is no anchor. */
function insertAt<T extends { id: string }>(
  rest: T[],
  moved: T[],
  anchorId: string | null,
  position: DropPosition
): T[] {
  const anchorIdx = anchorId ? rest.findIndex((x) => x.id === anchorId) : -1;
  if (anchorIdx < 0) return [...rest, ...moved];
  const at = position === "before" ? anchorIdx : anchorIdx + 1;
  return [...rest.slice(0, at), ...moved, ...rest.slice(at)];
}

/**
 * Folder data and operations shared by every navigation view (directory
 * sidebar and grid). Moves show at once and are undone if saving fails.
 */
export function useFolderBoard<T extends NavigationItem>({
  moduleType,
  folders,
  items,
  compareItems = byManualOrder,
  onChanged,
}: FolderBoardOptions<T>) {
  const [pending, setPending] = useState<Placement | null>(null);

  const sortedFolders = useMemo(() => {
    const order = (f: FolderItem) => pending?.folderOrder.get(f.id) ?? f.sort_order;
    return [...folders].sort(
      (a, b) => order(a) - order(b) || a.name.localeCompare(b.name)
    );
  }, [folders, pending]);

  const sortedItems = useMemo(() => {
    if (!pending) return [...items].sort(compareItems);
    return items
      .map((it) => ({ ...it, ...pending.itemPlaces.get(it.id) }))
      .sort(byManualOrder);
  }, [items, compareItems, pending]);

  const { itemsByFolder, ungrouped } = useMemo(() => {
    const map = new Map<string, T[]>(sortedFolders.map((f) => [f.id, []]));
    const rest: T[] = [];
    for (const item of sortedItems) (map.get(item.folderId) ?? rest).push(item);
    return { itemsByFolder: map, ungrouped: rest };
  }, [sortedFolders, sortedItems]);

  const persist = useCallback(
    async (nextFolders: FolderItem[], buckets: Map<string, T[]>) => {
      const folder_orders = nextFolders.map((f, idx) => ({ id: f.id, sort_order: idx }));
      const item_orders = Array.from(buckets).flatMap(([folder_id, list]) =>
        list.map((it, idx) => ({ id: it.id, folder_id, sort_order: idx }))
      );
      setPending({
        folderOrder: new Map(folder_orders.map((f) => [f.id, f.sort_order])),
        itemPlaces: new Map(
          item_orders.map((it) => [
            it.id,
            { folderId: it.folder_id, sortOrder: it.sort_order },
          ])
        ),
      });
      try {
        await api.reorderFolders({ module_type: moduleType, folder_orders, item_orders });
        await onChanged();
      } finally {
        setPending(null);
      }
    },
    [moduleType, onChanged]
  );

  const moveFolders = useCallback(
    async (folderIds: string[], anchorId: string, position: DropPosition) => {
      const ids = new Set(folderIds);
      if (ids.has(anchorId)) return;
      const moved = sortedFolders.filter((f) => ids.has(f.id));
      const rest = sortedFolders.filter((f) => !ids.has(f.id));
      if (moved.length === 0 || !rest.some((f) => f.id === anchorId)) return;
      await persist(
        insertAt(rest, moved, anchorId, position),
        new Map([...itemsByFolder, ["", ungrouped]])
      );
    },
    [sortedFolders, itemsByFolder, ungrouped, persist]
  );

  /** `folderId` "" is the top level; without an anchor items go to the end. */
  const moveItems = useCallback(
    async (
      itemIds: string[],
      folderId: string,
      anchorId: string | null = null,
      position: DropPosition = "after"
    ) => {
      const ids = new Set(itemIds);
      if (anchorId && ids.has(anchorId)) return;
      const moved = sortedItems.filter((it) => ids.has(it.id));
      if (moved.length === 0) return;
      const buckets = new Map<string, T[]>([...itemsByFolder, ["", ungrouped]]);
      if (!buckets.has(folderId)) return;
      for (const [key, list] of buckets) {
        const rest = list.filter((it) => !ids.has(it.id));
        buckets.set(
          key,
          key === folderId ? insertAt(rest, moved, anchorId, position) : rest
        );
      }
      await persist(sortedFolders, buckets);
    },
    [sortedFolders, sortedItems, itemsByFolder, ungrouped, persist]
  );

  const createFolder = useCallback(
    async (name: string) => {
      await api.createFolder({ module_type: moduleType, name });
      await onChanged();
    },
    [moduleType, onChanged]
  );

  const renameFolder = useCallback(
    async (folderId: string, name: string) => {
      await api.updateFolder(folderId, { name });
      await onChanged();
    },
    [onChanged]
  );

  const setFolderCollapsed = useCallback(
    async (folderId: string, collapsed: boolean) => {
      await api.updateFolder(folderId, { collapsed });
      await onChanged();
    },
    [onChanged]
  );

  const deleteFolder = useCallback(
    async (folderId: string) => {
      await api.deleteFolder(folderId);
      await onChanged();
    },
    [onChanged]
  );

  return {
    sortedFolders,
    sortedItems,
    itemsByFolder,
    ungrouped,
    moveFolders,
    moveItems,
    createFolder,
    renameFolder,
    setFolderCollapsed,
    deleteFolder,
  };
}
