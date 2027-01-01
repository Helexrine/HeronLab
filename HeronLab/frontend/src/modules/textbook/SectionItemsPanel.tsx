import React, { useCallback, useEffect, useState } from "react";
import { picked as ticked, useDragPick } from "../../components/framework/useDragPick";
import type { JobRecord } from "../../api";
import { textbookApi, type BookSection } from "./api";
import { MapToButtons } from "../../components/framework/materials/MapButtons";
import type { StartMapping } from "../../components/framework/types";
import { useMappingText } from "../../components/mappingText";
import { InlineJobProgress } from "../../components/TaskProgressCenter";

/** The rows below a section that belong to it, itself included. */
export function sectionWithChildren(sections: BookSection[], index: number): BookSection[] {
  const result = [sections[index]];
  for (let i = index + 1; i < sections.length && sections[i].level > sections[index].level; i++) {
    result.push(sections[i]);
  }
  return result;
}

interface Props {
  workspaceId: string;
  jobs: JobRecord[];
  onStarted: () => void;
  onReview: (key: string) => void;
  onStartMapping?: (tabId: string, start: StartMapping) => void;
  isTabVisible?: (tabId: string) => boolean;
  onError: (message: string) => void;
}

export const SectionItemsPanel: React.FC<Props> = ({
  workspaceId,
  jobs,
  onStarted,
  onReview,
  onStartMapping,
  isTabVisible,
  onError,
}) => {
  const mt = useMappingText();
  const [sections, setSections] = useState<BookSection[]>([]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const finished = jobs.filter((j) => ["item_extract", "book_ingest"].includes(j.kind) && j.finished_at).length;

  const load = useCallback(async () => {
    try {
      setSections(await textbookApi.listSections(workspaceId));
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    }
  }, [workspaceId, onError]);

  useEffect(() => {
    setSections([]);
    setPicked(new Set());
  }, [workspaceId]);
  useEffect(() => {
    void load();
  }, [load, finished]);

  const toggle = (index: number) => {
    const keys = sectionWithChildren(sections, index).map((s) => s.key);
    setPicked((old) => {
      const next = new Set(old);
      const on = !next.has(sections[index].key);
      keys.forEach((k) => (on ? next.add(k) : next.delete(k)));
      return next;
    });
  };

  // A box ticks the rows it crosses, not what belongs below them.
  const dragPick = useDragPick((keys, on) => setPicked((old) => ticked(old, keys, on)));

  const chosen = sections.filter((s) => picked.has(s.key) && s.has_text).map((s) => s.key);
  const extract = async () => {
    try {
      await textbookApi.extractSections(workspaceId, chosen);
      setPicked(new Set());
      onStarted();
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="panel">
      <div className="map-spread">
        <h3>{mt("stepD")}</h3>
        <div className="map-row">
          <MapToButtons
            module="textbook"
            containerId={workspaceId}
            unitKeys={chosen}
            kinds={["text_item"]}
            isTabVisible={isTabVisible}
            onStartMapping={onStartMapping}
          />
          <button type="button" className="primary" disabled={!chosen.length} onClick={() => void extract()}>
            {mt("extract", { count: chosen.length })}
          </button>
        </div>
      </div>
      <p className="muted">{mt("stepDHint")}</p>
      <InlineJobProgress jobs={jobs} kinds={["item_extract"]} />
      {sections.length === 0 ? (
        <div className="muted">{mt("noSections")}</div>
      ) : (
        <div ref={dragPick} style={{ maxHeight: 520, overflow: "auto" }}>
          <table>
            <thead>
              <tr>
                <th style={{ width: 46 }}>{mt("pick")}</th>
                <th>{mt("section")}</th>
                <th style={{ width: 95 }}>{mt("pages")}</th>
                <th>{mt("status")}</th>
              </tr>
            </thead>
            <tbody>
              {sections.map((s, i) => {
                const family = sectionWithChildren(sections, i);
                const end = Math.max(...family.map((f) => f.page_end));
                const partly = !s.item_count && family.some((f) => f.item_count);
                return (
                  <tr key={s.key} data-pick-id={s.key}>
                    <td>
                      <input
                        type="checkbox"
                        data-tick="row"
                        aria-label={`${s.code} ${s.title}`}
                        checked={picked.has(s.key)}
                        disabled={!family.some((f) => f.has_text)}
                        onChange={() => toggle(i)}
                      />
                    </td>
                    <td style={{ paddingLeft: 8 + Math.max(0, s.level - 1) * 28 }}>
                      {s.code && <strong style={{ marginRight: 8 }}>{s.code}</strong>}
                      {s.title}
                    </td>
                    <td className="muted">{end > s.page_start ? `${s.page_start}–${end}` : s.page_start}</td>
                    <td>
                      {s.item_count ? (
                        <span className="map-row">
                          <span className="badge done">{mt("extracted", { count: s.item_count })}</span>
                          {s.pending > 0 && <span className="badge running">{mt("toCheck", { count: s.pending })}</span>}
                          <button type="button" onClick={() => onReview(s.key)}>
                            {mt("check")}
                          </button>
                        </span>
                      ) : partly ? (
                        <span className="muted">{mt("partly")}</span>
                      ) : (
                        s.has_text && <span className="badge">{mt("notExtracted")}</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
