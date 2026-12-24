import katex from "katex";
import "katex/dist/katex.min.css";
import React from "react";

const FORMULA = /(\$\$[^$]+\$\$|(?<!\\)\$[^$\n]+?(?<!\\)\$)/;

/**
 * The words of a doubt with their formulas typeset, so that they can be compared with the page.
 * A piece of a table or of markup, or half a formula, stays as the text it is.
 */
export function doubtWords(text: string): React.ReactNode {
  const parts = text.split(FORMULA);
  const outside = parts.filter((_, i) => i % 2 === 0).join("");
  if (parts.length === 1 || /[$|\n]|<\/?[A-Za-z]/.test(outside)) return text;
  try {
    return parts.map((part, i) => {
      if (i % 2 === 0) return part;
      const tex = part.replace(/^\$+|\$+$/g, "");
      const html = katex.renderToString(tex, { throwOnError: true });
      return <span key={i} dangerouslySetInnerHTML={{ __html: html }} />;
    });
  } catch {
    return text;
  }
}
