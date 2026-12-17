/**
 * Where the focused photo sits among the photos with issues in the view (the Issues box's
 * "4 of 13" with its arrows, Spec 7). One engine call per view or change; the engine's order is
 * the grid's (sortFor).
 */
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { Filter, IssueKind } from "../api/types";
import type { IssueNav } from "../components/IssuesBox";
import { photoStore } from "./photoStore";
import { sortFor } from "./useGridData";

export function useIssueNav(
  filter: Filter | null,
  issues: readonly IssueKind[],
  newestFirst: boolean,
  focus: number | null,
  token: number,
  onGo: (id: number) => void,
): IssueNav | null {
  const [ids, setIds] = useState<number[]>([]);
  const key = JSON.stringify(filter) + newestFirst + token;

  useEffect(() => {
    let live = true;
    const withIssue = combineFilters(filter, makeFilter([{ type: "rule", kind: "issue", issues: [...issues] }]));
    call("filters/list_photos", { filter: withIssue, sort: sortFor(newestFirst), page_size: 1000 })
      .then((page) => {
        if (!live) return;
        photoStore.put(page.items);
        setIds(page.items.map((p) => p.photo_id));
      })
      .catch(() => live && setIds([]));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const at = focus === null ? -1 : ids.indexOf(focus);
  const step = useCallback(
    (by: number) => {
      if (!ids.length) return;
      const from = at < 0 ? (by > 0 ? -1 : 0) : at;
      onGo(ids[(from + by + ids.length) % ids.length]);
    },
    [ids, at, onGo],
  );
  if (at < 0 || !ids.length) return null;
  return { at: at + 1, total: ids.length, prev: () => step(-1), next: () => step(1) };
}
