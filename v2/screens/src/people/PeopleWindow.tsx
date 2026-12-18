/**
 * Settings › People (CC-004, D-39): everyone whose photos the archive keeps, the operator first.
 * Add someone, such as a partner whose phone is imported, and rename anyone (the operator too).
 * Nobody is removed: sources, photos and filters keep pointing at a person. No logins yet
 * (version 3 adds them); each person is a name to own photos and build filters with.
 */
import { useState } from "react";
import { call } from "../api/client";
import type { Person } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import "./people.css";
import { usePeople } from "./people";

export function PeopleWindow({ onClose }: { onClose: () => void }) {
  const { notify, fail } = useNotices();
  const { people, reload } = usePeople();
  const [newName, setNewName] = useState("");
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  // Opened from Settings (People…): it sits over Settings and goes back to it; from Help, back to photos.
  const [fromSettings] = useState(() => !!document.querySelector(".st-window"));

  const add = async () => {
    if (!newName.trim()) {
      notify("Type the person's name first.");
      return;
    }
    try {
      const p = await call("settings/add_person", { name: newName.trim() });
      setNewName("");
      await reload();
      notify(`${p.name} is added. Choose them as the owner of an import source, or in Whose photos.`, "done");
    } catch (e) {
      fail(e, "Adding a person");
    }
  };

  const rename = async (p: Person) => {
    if (!renaming) return;
    if (!renaming.name.trim()) {
      notify("A person needs a name.");
      return;
    }
    try {
      await call("settings/update_person", { person_id: p.person_id, name: renaming.name.trim() });
      setRenaming(null);
      await reload();
    } catch (e) {
      fail(e, `Renaming ${p.name}`);
    }
  };

  return (
    <Modal title="Settings › People" onClose={onClose} className="people-window" back overTop backLabel={fromSettings ? "Back to Settings" : undefined}>
      <p className="muted small">
        Whose photos the archive keeps. Each import source has an owner, and its photos are theirs from the moment they are filed. A later version lets
        each person sign in and see their own photos or shared albums.
      </p>
      <ul className="people-list" aria-label="People">
        {people.map((p) => (
          <li key={p.person_id} className="people-row">
            {renaming?.id === p.person_id ? (
              <>
                <input
                  className="input"
                  autoFocus
                  aria-label={`New name for ${p.name}`}
                  value={renaming.name}
                  onChange={(e) => setRenaming({ id: p.person_id, name: e.target.value })}
                  onKeyDown={(e) => {
                    e.stopPropagation();
                    if (e.key === "Enter") void rename(p);
                    if (e.key === "Escape") setRenaming(null);
                  }}
                />
                <button className="btn primary" onClick={() => void rename(p)}>
                  Save
                </button>
                <button className="btn ghost" onClick={() => setRenaming(null)}>
                  Cancel
                </button>
              </>
            ) : (
              <>
                <strong>{p.name}</strong>
                {p.is_operator && <span className="muted small">you</span>}
                <span className="spacer" />
                <button className="link" onClick={() => setRenaming({ id: p.person_id, name: p.name })}>
                  Rename
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      <div className="row-gap">
        <input
          className="input"
          placeholder="Name, such as Anna"
          aria-label="New person's name"
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter") void add();
          }}
        />
        <button className="btn" onClick={() => void add()}>
          Add person
        </button>
      </div>
    </Modal>
  );
}
