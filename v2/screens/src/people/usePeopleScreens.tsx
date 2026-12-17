/**
 * Photo Review's hook into the people screens (CC-004, D-39): openPeople() (the Settings window's
 * People…) and setOwner() (right-click on a photo › Set owner…) for the selected photos. Loading the people here also lets the filter
 * bar name them on "Whose photos" chips.
 */
import { useState, type ReactNode } from "react";
import { useNotices } from "../state/notices";
import { PeopleWindow } from "./PeopleWindow";
import { SetOwnerDialog } from "./SetOwnerDialog";
import { usePeople } from "./people";

export function usePeopleScreens(selectedIds: number[], onChanged: () => void): {
  openPeople: () => void;
  setOwner: () => void;
  element: ReactNode;
} {
  const { notify } = useNotices();
  usePeople();
  const [shown, setShown] = useState<null | "people" | "owner">(null);
  const [ids, setIds] = useState<number[]>([]);

  const setOwner = () => {
    if (!selectedIds.length) {
      notify("Choose photos first: click one in the grid, or Ctrl+A for all.");
      return;
    }
    setIds(selectedIds);
    setShown("owner");
  };

  const element =
    shown === "people" ? (
      <PeopleWindow onClose={() => setShown(null)} />
    ) : shown === "owner" ? (
      <SetOwnerDialog ids={ids} onDone={onChanged} onClose={() => setShown(null)} />
    ) : null;

  return {
    openPeople: () => setShown("people"),
    setOwner,
    element,
  };
}
