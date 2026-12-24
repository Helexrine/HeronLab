import { useEffect, useMemo, useState } from "react";
import { formerPlace, type ModulePlace } from "../../components/framework/place";
import type { OpenItem } from "../../components/framework/map/ItemMap";
import { listedBy, ROOT_KEY } from "../../components/framework/map/mapLayout";
import type { MapItem } from "../../components/framework/map/types";
import { SYLLABUS_ROOT, type SyllabusMapData } from "./syllabusMap";

interface Stop {
  center: string;
  expanded: Set<string>;
}

interface Place extends Stop {
  syllabusId: string;
  routeId: string;
  history: Stop[];
  open: OpenItem[];
}

/** The item a syllabus was left at. */
function leftAt(place: ModulePlace, syllabusId: string): string {
  let former = "";
  try {
    former = JSON.parse(formerPlace("heron.syllabus.mapPlace.v1") || "{}")[syllabusId] || "";
  } catch {
    // an unreadable value is no place
  }
  return place.read("mapCenter", former, syllabusId);
}

/** An item with its own branches unfolded, so that what it holds is in view. */
function stopAt(byId: Map<string, MapItem>, center: string): Stop {
  const branches = byId.get(center)?.branches ?? [];
  return { center, expanded: new Set(branches.map((b) => `${ROOT_KEY}/${b.id}`)) };
}

/**
 * Where the user is in the map of a syllabus. Another route starts at the top again; another
 * syllabus at where it was left.
 */
export function useSyllabusMapPlace(
  kept: ModulePlace,
  syllabusId: string,
  routeId: string,
  data: SyllabusMapData | null
) {
  const [stored, setStored] = useState<Place | null>(null);
  const byId = useMemo(() => new Map((data?.items ?? []).map((i) => [i.id, i])), [data]);
  const above = useMemo(() => listedBy(byId.values(), "child"), [byId]);

  const place = useMemo((): Place | null => {
    if (!data) return null;
    const same = stored?.syllabusId === syllabusId;
    const sameRoute = same && stored.routeId === routeId;
    if (sameRoute && byId.has(stored.center)) return stored;
    // Gone after a new extraction, or another route: back to the top.
    const left = same ? "" : leftAt(kept, syllabusId);
    const center = left && byId.has(left) ? left : SYLLABUS_ROOT;
    return { ...stopAt(byId, center), syllabusId, routeId, history: [], open: [] };
  }, [data, stored, kept, syllabusId, routeId, byId]);

  useEffect(() => {
    if (!place) return;
    if (place !== stored) setStored(place);
    kept.write("mapCenter", place.center, place.syllabusId);
  }, [kept, place, stored]);

  const change = (next: (place: Place) => Partial<Place>) => {
    if (place) setStored({ ...place, ...next(place) });
  };

  const history = place?.history.filter((stop) => byId.has(stop.center)) ?? [];
  const previous = history[history.length - 1];
  // Without a way back of the user's own, "back" leads one level up.
  const backTo = previous?.center ?? (place && above.get(place.center)?.[0]?.id);

  return {
    place,
    byId,
    previousId: previous?.center,
    backTo: backTo ? byId.get(backTo) : undefined,
    enter: (id: string) =>
      change((p) =>
        id === p.center || !byId.has(id)
          ? {}
          : {
              ...stopAt(byId, id),
              history: [...p.history, { center: p.center, expanded: p.expanded }],
              open: [],
            }
      ),
    goBack: () => {
      if (!backTo) return;
      change(() => ({
        ...(previous ?? stopAt(byId, backTo)),
        history: history.slice(0, -1),
        open: [],
      }));
    },
    toggle: (key: string) =>
      change((p) => {
        const expanded = new Set(p.expanded);
        if (!expanded.delete(key)) {
          expanded.add(key);
          return { expanded };
        }
        return { expanded, open: p.open.filter((o) => !o.key.startsWith(`${key}/`)) };
      }),
    open: (key: string, id: string) =>
      change((p) => ({ open: [...p.open.filter((o) => o.id !== id), { key, id }] })),
    close: (key: string) => change((p) => ({ open: p.open.filter((o) => o.key !== key) })),
    closeAll: () => change(() => ({ open: [] })),
  };
}
