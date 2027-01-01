import React, { useCallback } from "react";
import { api } from "../../api";
import { knowledgeApi } from "./api";
import { SidecarPageCard } from "../../components/framework/SidecarPageCard";
import type { PageRef } from "../../components/PageImage";

interface PageImageCardProps {
  cardId: string;
  refData: PageRef;
  bookShort?: string;
  pinned: boolean;
  size?: { width: number; height: number };
  onPageChange: (newPage: number) => void;
  onTogglePin: () => void;
  onClose: () => void;
  onResize: (size: { width: number; height: number }) => void;
  onResetSize: () => void;
  onInsertCrop?: (markdown: string) => void;
}

/** Knowledge-card thin wrapper around shared SidecarPageCard with textbook page loading and cropping. */
export const PageImageCard: React.FC<PageImageCardProps> = ({
  cardId,
  refData,
  bookShort,
  pinned,
  size,
  onPageChange,
  onTogglePin,
  onClose,
  onResize,
  onResetSize,
  onInsertCrop,
}) => {
  const loadPage = useCallback(
    (p: number) => api.getMaterialPage(refData.workspaceId, p, refData.find),
    [refData.workspaceId, refData.find]
  );

  const handleCrop = useCallback(
    async (rect: [number, number, number, number], page: number) => {
      const res = await knowledgeApi.cropCardAsset(cardId, {
        workspace_id: refData.workspaceId,
        page,
        rect,
      });
      const citationText =
        res.citation ||
        `[${res.book_short || bookShort || refData.workspaceId} p.${page}](#src/${encodeURIComponent(refData.workspaceId)}/${page})`;
      onInsertCrop?.(`![](${res.url}) ${citationText}`);
    },
    [cardId, refData.workspaceId, bookShort, onInsertCrop]
  );

  return (
    <SidecarPageCard
      title={bookShort || refData.workspaceId}
      loadKey={`${refData.workspaceId}:${refData.find ?? ""}`}
      page={refData.page}
      loadPage={loadPage}
      pinned={pinned}
      size={size}
      onPageChange={onPageChange}
      onTogglePin={onTogglePin}
      onClose={onClose}
      onResize={onResize}
      onResetSize={onResetSize}
      onCrop={handleCrop}
    />
  );
};
