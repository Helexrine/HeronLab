import React, { useEffect, useState } from "react";
import { api } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";

/** Recognised text; pictures the OCR engine cut out are served next to the paper. */
export const Transcript: React.FC<{ paperId: string; markdown: string }> = ({
  paperId,
  markdown,
}) => {
  const [base, setBase] = useState("");
  useEffect(() => {
    void api.paperFileUrl(paperId, "").then(setBase);
  }, [paperId]);
  return (
    <MarkdownBody
      className="pp-text"
      markdown={markdown.replace(/(\]\(|src=["'])fig-/g, `$1${base}fig-`)}
    />
  );
};
