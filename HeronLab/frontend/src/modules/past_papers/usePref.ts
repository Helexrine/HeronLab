import { usePref as useStored } from "../../components/framework/remember";

/** A past-papers choice kept between visits. */
export function usePref<T>(key: string, initial: T): [T, (value: T) => void] {
  return useStored(`heron.papers.${key}`, initial);
}
