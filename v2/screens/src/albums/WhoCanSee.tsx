/**
 * Who can see it (CC-019; mockup right panel): "You" is always there; each other person is a chip
 * with ×. "+ Add person…" lists the people the archive knows (Settings › People), ending with
 * "New person…", which adds one (settings.add_person) and shares with them. Stored only: sharing to
 * other computers and phones starts with 4.0, as the note says.
 */
import { Plus, User, X } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { Person } from "../api/types";
import { Popover } from "../components/Popover";
import { useNotices } from "../state/notices";

export const SHARE_NOTE = "They see this album’s photos, whoever’s photos they are. Sharing to other computers and phones starts with version 4.0.";

export function WhoCanSee({ people: ids, onChange }: { people: number[]; onChange: (ids: number[]) => void }) {
  const { notify, fail } = useNotices();
  const [known, setKnown] = useState<Person[]>([]);
  const [open, setOpen] = useState(false);
  const [typing, setTyping] = useState<string | null>(null);

  useEffect(() => {
    call("settings/list_people", {})
      .then(setKnown)
      .catch(() => setKnown([]));
  }, []);

  const nameOf = (id: number) => known.find((p) => p.person_id === id)?.name ?? `Person ${id}`;
  const others = known.filter((p) => !p.is_operator && !ids.includes(p.person_id));

  const addNew = async () => {
    const name = (typing ?? "").trim();
    if (!name) return notify("Type the person's name first.");
    try {
      const p = await call("settings/add_person", { name });
      setKnown((k) => [...k, p]);
      setTyping(null);
      setOpen(false);
      onChange([...ids, p.person_id]);
    } catch (e) {
      fail(e, "New person");
    }
  };

  return (
    <div className="al-who">
      <div className="al-chips-row">
        <span className="al-person you">
          <User size={12} aria-hidden="true" /> You
        </span>
        {ids.map((id) => (
          <span key={id} className="al-person">
            <User size={12} aria-hidden="true" /> {nameOf(id)}
            <button className="al-person-x" aria-label={`Stop sharing with ${nameOf(id)}`} onClick={() => onChange(ids.filter((x) => x !== id))}>
              <X size={11} aria-hidden="true" />
            </button>
          </span>
        ))}
      </div>
      <div className="shortcut-wrap">
        <button className="link al-add" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Plus size={13} aria-hidden="true" /> Add person…
        </button>
        {open && (
          <Popover onClose={() => { setOpen(false); setTyping(null); }} label="Add person" className="al-people-pop">
            <ul className="menu-list-inline">
              {others.map((p) => (
                <li key={p.person_id}>
                  <button className="menu-item" onClick={() => { setOpen(false); onChange([...ids, p.person_id]); }}>
                    <User size={12} aria-hidden="true" /> {p.name}
                  </button>
                </li>
              ))}
              {!others.length && <li className="muted small al-pad">Everyone the archive knows can see it already.</li>}
              <li>
                {typing === null ? (
                  <button className="menu-item" onClick={() => setTyping("")}>
                    <Plus size={12} aria-hidden="true" /> New person…
                  </button>
                ) : (
                  <span className="al-row-gap al-pad">
                    <input className="input" autoFocus aria-label="New person's name" placeholder="Name" value={typing} onChange={(e) => setTyping(e.target.value)} onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Enter") void addNew(); }} />
                    <button className="btn" onClick={() => void addNew()}>Add</button>
                  </span>
                )}
              </li>
            </ul>
          </Popover>
        )}
      </div>
      <p className="muted small">{SHARE_NOTE}</p>
    </div>
  );
}
