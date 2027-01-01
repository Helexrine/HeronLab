import React, { useEffect, useState } from "react";
import { pastPapersApi } from "./api";
import { useMarkLook, type TextMark } from "../../components/framework/MarkedText";
import type { TextDoubt } from "../../components/framework/TextDoubtList";
import { MarkdownBody } from "../../components/MarkdownReader";
import { markMarkdown } from "./markMarkdown";

export interface TranscriptMarks {
  marks: TextMark[];
  doubts: TextDoubt[];
  focused: string;
  onPick: (id: string) => void;
}

/** Recognised text; pictures the OCR engine cut out are served next to the paper. */
export const Transcript: React.FC<{ paperId: string; markdown: string; check?: TranscriptMarks }> = ({
  paperId,
  markdown,
  check,
}) => {
  const [base, setBase] = useState("");
  const look = useMarkLook();
  useEffect(() => {
    void pastPapersApi.paperFileUrl(paperId, "").then(setBase);
  }, [paperId]);
  // Marks go in before the picture addresses change the length of the text.
  const marked = check
    ? markMarkdown(markdown, check.marks, check.doubts, (doubt) => look(doubt, false), check.focused)
    : markdown;
  return (
    <div
      onClick={(e) => {
        const mark = (e.target as HTMLElement).closest("[data-mark]");
        if (mark) check?.onPick(mark.getAttribute("data-mark") ?? "");
      }}
    >
      <MarkdownBody
        className="pp-text"
        markdown={marked.replace(/(\]\(|src=["'])fig-/g, `$1${base}fig-`)}
      />
    </div>
  );
};
