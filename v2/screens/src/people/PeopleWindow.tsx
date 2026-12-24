/**
 * Settings › People (CC-004, D-39): everyone whose photos the archive keeps, the operator first.
 * Add someone, such as a partner whose phone is imported, rename anyone (the operator too), and remove anyone but
 * you (CC-097). Removing never deletes a photo: when they own photos the window says how many, asks who gets them
 * (no owner, which means you, or another person) and asks twice. Rename and Remove each have Undo (Ctrl+Z).
 * No logins yet; each person is a name to own photos and build filters with.
 */
import { useState } from "react";
import { call } from "../api/client";
import type { Person, PersonUse } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import "./people.css";
import { usePeople } from "./people";

export function PeopleWindow({ onClose }: { onClose: () => void }) {
  const { notify, fail } = useNotices();
  const { people, reload } = usePeople();
  const [newName, setNewName] = useState("");
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  // Removing someone: what they own, who gets their photos (null: no owner, so you), and whether "Yes" was chosen once.
  const [removing, setRemoving] = useState<{ person: Person; use: PersonUse; to: number | null; sure: boolean } | null>(null);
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
      const after = await call("settings/update_person", { person_id: p.person_id, name: renaming.name.trim() });
      setRenaming(null);
      await reload();
      if (after.name !== p.name)
        notify(`${p.name} is now called ${after.name}.`, "done", {
          label: "Undo",
          run: async () => {
            await call("settings/update_person", { person_id: p.person_id, name: p.name });
            await reload();
          },
        });
    } catch (e) {
      fail(e, `Renaming ${p.name}`);
    }
  };

  const askRemove = async (p: Person) => {
    try {
      const use = await call("settings/get_person_use", { person_id: p.person_id });
      setRenaming(null);
      setRemoving({ person: p, use, to: null, sure: false });
    } catch (e) {
      fail(e, `Removing ${p.name}`);
    }
  };

  const remove = async () => {
    if (!removing) return;
    const { person: p, use, to } = removing;
    if (use.photos > 0 && !removing.sure) {
      setRemoving({ ...removing, sure: true });
      return;
    }
    try {
      const r = await call("settings/remove_person", { person_id: p.person_id, photos_to: to });
      setRemoving(null);
      await reload();
      const whose = people.find((x) => x.person_id === r.photos_to)?.name ?? "you";
      const photos = r.photos_moved
        ? ` Their ${r.photos_moved.toLocaleString()} photo${r.photos_moved === 1 ? " belongs" : "s belong"} to ${whose} now. No photo was deleted.`
        : "";
      notify(`${p.name} is removed.${photos}`, "done", {
        label: "Undo",
        run: async () => {
          await call("settings/restore_person", { person_id: p.person_id });
          await reload();
        },
      });
    } catch (e) {
      fail(e, `Removing ${p.name}`);
    }
  };

  const me = people.find((x) => x.is_operator);
  const others = removing ? people.filter((x) => x.person_id !== removing.person.person_id && !x.is_operator) : [];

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
                {!p.is_operator && (
                  <button className="link" onClick={() => void askRemove(p)}>
                    Remove
                  </button>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {removing && (
        <div className="people-remove" role="group" aria-label={`Remove ${removing.person.name}`}>
          {removing.use.photos === 0 ? (
            <p>
              Remove {removing.person.name}? They own no photos.
              {removing.use.sources > 0 && ` Their ${removing.use.sources} import source${removing.use.sources === 1 ? "" : "s"} will be yours.`}
            </p>
          ) : removing.sure ? (
            <p>
              <strong>Are you sure?</strong> {removing.use.photos.toLocaleString()} photo{removing.use.photos === 1 ? "" : "s"} will belong to{" "}
              {removing.to === null ? `no one else (${me?.name ?? "you"})` : people.find((x) => x.person_id === removing.to)?.name}. No photo is deleted, and
              Undo puts everything back.
            </p>
          ) : (
            <>
              <p>
                {removing.person.name} owns {removing.use.photos.toLocaleString()} photo{removing.use.photos === 1 ? "" : "s"}. No photo is deleted. Whose
                should they be?
              </p>
              <div className="answers" role="radiogroup" aria-label="Who gets the photos">
                <label className={`answer${removing.to === null ? " picked" : ""}`}>
                  <input type="radio" name="photos-to" checked={removing.to === null} onChange={() => setRemoving({ ...removing, to: null })} />
                  <span className="answer-text">
                    <strong>No owner</strong> <span className="muted small">(they count as {me?.name ?? "yours"}, the library owner)</span>
                  </span>
                </label>
                {others.map((o) => (
                  <label key={o.person_id} className={`answer${removing.to === o.person_id ? " picked" : ""}`}>
                    <input type="radio" name="photos-to" checked={removing.to === o.person_id} onChange={() => setRemoving({ ...removing, to: o.person_id })} />
                    <span className="answer-text">
                      <strong>{o.name}</strong>
                    </span>
                  </label>
                ))}
              </div>
            </>
          )}
          <div className="row-gap">
            <button className="btn primary" onClick={() => void remove()}>
              {removing.use.photos > 0 && !removing.sure ? "Next" : `Yes, remove ${removing.person.name}`}
            </button>
            <button className="btn ghost" onClick={() => setRemoving(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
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
