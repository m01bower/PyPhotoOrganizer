/**
 * The people whose photos the archive keeps (CC-004, D-39), shared by Settings › People, the owner
 * of each import source, the "Whose photos" filter and Set owner…. One list, loaded from
 * settings.list_people and kept here so a filter chip can name a person without asking again.
 */
import { useLibraryVersion } from "../state/changes";
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import type { Person } from "../api/types";

let known: Person[] = [];
const listeners = new Set<(p: Person[]) => void>();

function keep(list: Person[]): Person[] {
  known = list;
  listeners.forEach((l) => l(list));
  return list;
}

export async function loadPeople(): Promise<Person[]> {
  return keep(await call("settings/list_people", {}));
}

/** A person's name, as last loaded; "Me" stays the operator's own name until renamed. */
export function personName(id: number): string {
  return known.find((p) => p.person_id === id)?.name ?? `Person ${id}`;
}

/** The people, loaded once per screen and refreshed whenever any screen reloads them. */
export function usePeople(): { people: Person[]; reload: () => Promise<Person[]> } {
  const [people, setPeople] = useState<Person[]>(known);
  const version = useLibraryVersion("settings");
  useEffect(() => {
    listeners.add(setPeople);
    loadPeople().catch(() => undefined); // the screens still work without names
    return () => {
      listeners.delete(setPeople);
    };
  }, []);
  useEffect(() => {
    if (version) loadPeople().catch(() => undefined);
  }, [version]);
  return { people, reload: useCallback(loadPeople, []) };
}
