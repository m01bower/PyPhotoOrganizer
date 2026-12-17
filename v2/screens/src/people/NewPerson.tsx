/**
 * "New person…" wherever an owner is picked: the Import screen's Whose photos column, Set owner…
 * and the Whose photos filter rule. A small inline field asks for the name, adds the person with
 * settings.add_person, reloads the one shared people list (so every screen shows them at once) and
 * hands the person back. A name already on the list, ignoring case, is not added twice: the field
 * says so and offers to use that person. Cancel changes nothing.
 */
import { useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { Person } from "../api/types";
import "./people.css";
import { loadPeople, usePeople } from "./people";

/** The words of the choice at the end of each list of people. */
export const NEW_PERSON = "New person…";

function sameName(people: Person[], name: string): Person | undefined {
  const n = name.toLowerCase();
  return people.find((p) => p.name.toLowerCase() === n);
}

/** The engine's refusal in plain words ("name: at most 100 characters" becomes "At most 100 characters."). */
function refusal(e: unknown): string {
  if (e instanceof ApiCallError && e.code === "INVALID_INPUT") {
    const why = e.message.replace(/^[a-z_]+:\s*/, "");
    return `${why.charAt(0).toUpperCase()}${why.slice(1)}.`;
  }
  return e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e);
}

export function NewPersonField({ onAdded, onCancel }: { onAdded: (p: Person) => void | Promise<void>; onCancel: () => void }) {
  const { people } = usePeople();
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [existing, setExisting] = useState<Person | null>(null);

  const say = (words: string | null, other: Person | null = null) => {
    setProblem(words);
    setExisting(other);
  };

  const add = async () => {
    const clean = name.trim();
    if (!clean) return say("Type the person's name first.");
    const known = sameName(people, clean);
    if (known) return say(`${known.name} is already on the list.`, known);
    try {
      const p = await call("settings/add_person", { name: clean });
      await loadPeople();
      await onAdded(p);
    } catch (e) {
      if (e instanceof ApiCallError && e.code === "CONFLICT") {
        const list = await loadPeople().catch(() => people);
        const other = list.find((p) => p.person_id === e.details.person_id) ?? sameName(list, clean);
        if (other) return say(`${other.name} is already on the list.`, other);
      }
      say(`Adding ${clean}: ${refusal(e)}`);
    }
  };

  return (
    <div className="new-person" role="group" aria-label="New person">
      <div className="row-gap">
        <input
          className="input"
          autoFocus
          placeholder="Name, such as Anna"
          aria-label="New person's name"
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            say(null);
          }}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter") void add();
            if (e.key === "Escape") onCancel();
          }}
        />
        <button className="btn primary" onClick={() => void add()}>
          Add
        </button>
        <button className="btn ghost" onClick={onCancel}>
          Cancel
        </button>
      </div>
      {problem && (
        <div className="new-person-problem" role="alert">
          <span>{problem}</span>
          {existing && (
            <button className="link" onClick={() => void onAdded(existing)}>
              Use {existing.name}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
