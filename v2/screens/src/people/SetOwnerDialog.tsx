/**
 * Set owner… for the selected photos (CC-004 item 3): choose whose photos they are. Photos keep
 * their owner when their import source changes owner later; this is how to change those already in
 * the archive. Calls archive.set_photo_owner and reports what it could not change. "New person…" at
 * the end adds someone and makes them the owner of these photos in one go.
 */
import { useState } from "react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import { goneFromView } from "../state/useSelectionPrune";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { NEW_PERSON, NewPersonField } from "./NewPerson";
import { usePeople } from "./people";
import { reasonsWords } from "../state/failureWords";

/** Whose the photos are now: person → photos, for Undo. */
async function ownersOf(ids: number[], people: number[]): Promise<Map<number, number[]>> {
  const out = new Map<number, number[]>();
  for (const person of people) {
    const gone = await goneFromView({ ...makeFilter([{ type: "rule", kind: "owner", person_ids: [person] }]), include_in_review: true }, ids);
    const own = ids.filter((id) => !gone.has(id));
    if (own.length) out.set(person, own);
  }
  return out;
}

export function SetOwnerDialog({ ids, onDone, onClose }: { ids: number[]; onDone: () => void; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const { people } = usePeople();
  const [chosen, setChosen] = useState<number | "new" | null>(null);
  const many = ids.length === 1 ? "this photo" : `these ${ids.length.toLocaleString()} photos`;

  const apply = async (owner: number | "new" | null = chosen, known?: string) => {
    if (owner === null) {
      notify("Choose whose photos they are first.");
      return;
    }
    if (owner === "new") {
      notify("Type the new person's name and choose Add.");
      return;
    }
    try {
      const before = await ownersOf(ids, people.map((p) => p.person_id));
      const r = await call("archive/set_photo_owner", { photo_ids: ids, person_id: owner });
      const name = known ?? people.find((p) => p.person_id === owner)?.name ?? "them";
      const left = r.failed.length ? ` ${r.failed.length} could not be changed: ${reasonsWords(r.failed)}` : "";
      notify(`${r.changed.toLocaleString()} photo${r.changed === 1 ? "" : "s"} now belong${r.changed === 1 ? "s" : ""} to ${name}.${left}`, r.failed.length ? "warn" : "done", r.changed ? {
        label: "Undo",
        run: async () => {
          for (const [person_id, photo_ids] of before) if (person_id !== owner) await call("archive/set_photo_owner", { photo_ids, person_id });
          onDone();
        },
      } : undefined);
      onDone();
      onClose();
    } catch (e) {
      fail(e, "Set owner");
    }
  };

  return (
    <Modal
      title="Set owner"
      onClose={onClose}
      foot={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void apply()}>
            Set owner
          </button>
        </>
      }
    >
      <p>Whose photos are {many}?</p>
      <div className="answers" role="radiogroup" aria-label="Owner">
        {people.map((p) => (
          <label key={p.person_id} className={`answer${chosen === p.person_id ? " picked" : ""}`}>
            <input type="radio" name="owner" checked={chosen === p.person_id} onChange={() => setChosen(p.person_id)} />
            <span className="answer-text">
              <strong>{p.name}</strong>
            </span>
          </label>
        ))}
        <label className={`answer${chosen === "new" ? " picked" : ""}`}>
          <input type="radio" name="owner" checked={chosen === "new"} onChange={() => setChosen("new")} />
          <span className="answer-text">
            <strong>{NEW_PERSON}</strong>
          </span>
        </label>
      </div>
      {chosen === "new" && <NewPersonField onCancel={() => setChosen(null)} onAdded={(p) => apply(p.person_id, p.name)} />}
      <p className="muted small">People are added and renamed in Settings › People.</p>
    </Modal>
  );
}
