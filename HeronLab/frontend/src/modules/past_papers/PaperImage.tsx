import React, { useEffect, useState } from "react";
import { pastPapersApi } from "./api";

/** A page image of a stored paper; the backend's address is only known at run time. */
export const PaperImage: React.FC<{
  paperId: string;
  name: string;
  alt: string;
  className?: string;
}> = ({ paperId, name, alt, className = "pp-page" }) => {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let cancelled = false;
    void pastPapersApi.paperFileUrl(paperId, name).then((url) => !cancelled && setSrc(url));
    return () => {
      cancelled = true;
    };
  }, [paperId, name]);
  return src ? <img className={className} src={src} alt={alt} loading="lazy" /> : null;
};
