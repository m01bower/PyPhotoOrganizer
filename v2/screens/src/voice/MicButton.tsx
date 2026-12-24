/**
 * The microphone in a text box (CC-092): press it (or Ctrl+M in the box), speak, and pause or press it again;
 * the words go into the box at the cursor, to be checked and kept with Enter. Nothing is searched or saved
 * by itself. Esc while listening throws the sound away. The first press offers the speech model download.
 *
 * The box keeps the focus: pressing the microphone never moves it out, so a Title being typed is not saved
 * half-way. While listening, the ring grows with the voice.
 */
import { Loader2, Mic } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { ApiCallError, call } from "../api/client";
import { useNotices } from "../state/notices";
import { micTrouble, startRecording, toWav, type Recording } from "./audio";
import { readVoiceTyping } from "./status";
import { VoiceSetup } from "./VoiceSetup";
import { putSpoken } from "./words";
import "./voice.css";

type Box = HTMLInputElement | HTMLTextAreaElement;

const NOTHING = "Nothing was heard. Press the microphone, speak, then pause.";

/** Ctrl+M (Cmd+M on a Mac): voice typing in the box that has the focus. */
export const isVoiceKey = (e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">) =>
  (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "m";

export function MicButton({ box, value, onChange, sentence = false, what }: {
  box: RefObject<Box>;
  value: string;
  onChange: (value: string) => void;
  /** A caption: whole sentences, full stop kept. */
  sentence?: boolean;
  /** "search", "title", … for the button's name. */
  what: string;
}) {
  const { notify, fail } = useNotices();
  const [phase, setPhase] = useState<"idle" | "listening" | "writing">("idle");
  const [level, setLevel] = useState(0);
  const [setup, setSetup] = useState(false);
  const rec = useRef<Recording | null>(null);
  const latest = useRef({ value, onChange });
  latest.current = { value, onChange };
  const alive = useRef(true);
  useEffect(() => () => {
    alive.current = false;
    rec.current?.cancel();
  }, []);

  const write = useCallback(async () => {
    const r = rec.current;
    if (!r) return;
    rec.current = null;
    const { samples, ended } = await r.stop();
    if (!alive.current) return;
    setLevel(0);
    if (ended === "nothing" || samples.length < 1600) {
      setPhase("idle");
      notify(NOTHING, "info");
      return;
    }
    setPhase("writing");
    try {
      const said = await call("voice/get_spoken_text", { audio: toWav(samples) });
      if (!alive.current) return;
      if (!said.heard) {
        notify(NOTHING, "info");
        return;
      }
      const el = box.current;
      el?.focus();
      const at = el && document.activeElement === el ? [el.selectionStart ?? latest.current.value.length, el.selectionEnd ?? latest.current.value.length] : [latest.current.value.length, latest.current.value.length];
      const put = putSpoken(latest.current.value, said.text, at[0], at[1], sentence);
      latest.current.onChange(put.value);
      requestAnimationFrame(() => el?.setSelectionRange?.(put.cursor, put.cursor));
    } catch (e) {
      if (e instanceof ApiCallError && e.code === "PRECONDITION_FAILED") setSetup(true);
      else fail(e, "Voice typing");
    } finally {
      if (alive.current) setPhase("idle");
    }
  }, [box, sentence, notify, fail]);

  const listen = useCallback(async () => {
    box.current?.focus();
    try {
      const r = await startRecording((l) => alive.current && setLevel(l));
      if (!alive.current) return r.cancel();
      rec.current = r;
      setPhase("listening");
      void r.ended.then((why) => why !== "stopped" && rec.current === r && void write());
    } catch (e) {
      notify(micTrouble(e), "warn");
    }
  }, [box, notify, write]);

  const press = useCallback(async () => {
    if (phase === "listening") return void write();
    if (phase === "writing") return notify("Still writing down what you said…", "info");
    try {
      const v = await readVoiceTyping();
      if (!v.can_run) return notify(v.why_not ?? "Voice typing cannot run on this computer.", "warn");
      if (!v.installed || v.download_job_id !== null) return setSetup(true);
    } catch (e) {
      return fail(e, "Voice typing");
    }
    await listen();
  }, [phase, write, listen, notify, fail]);

  const cancel = useCallback(() => {
    rec.current?.cancel();
    rec.current = null;
    setPhase("idle");
    setLevel(0);
    notify("Voice typing stopped; nothing was written.", "info");
  }, [notify]);

  // Ctrl+M in the box; Esc while listening (before the box's own keys, which React hears later)
  const pressRef = useRef(press);
  pressRef.current = press;
  const listening = phase === "listening";
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const key = (e: KeyboardEvent) => {
      if (isVoiceKey(e)) {
        e.preventDefault();
        e.stopPropagation();
        void pressRef.current();
      } else if (e.key === "Escape" && listening) {
        e.preventDefault();
        e.stopPropagation();
        cancel();
      }
    };
    el.addEventListener("keydown", key as EventListener);
    return () => el.removeEventListener("keydown", key as EventListener);
  }, [box, listening, cancel]);

  const label = listening ? "Stop listening and write the words" : phase === "writing" ? "Writing what you said" : `Speak the ${what} (Ctrl+M)`;
  return (
    <>
      <button
        type="button"
        className={`mic-btn ${phase}`}
        aria-label={label}
        aria-pressed={listening}
        title={listening ? "Listening… pause, or press again to stop (Esc throws it away)" : label}
        style={listening ? ({ "--voice-level": Math.min(1, level * 12).toFixed(2) } as React.CSSProperties) : undefined}
        onMouseDown={(e) => e.preventDefault()} // the box keeps the focus
        onClick={() => void press()}
      >
        {phase === "writing" ? <Loader2 size={15} className="spin" aria-hidden="true" /> : <Mic size={15} aria-hidden="true" />}
      </button>
      {listening && (
        <span className="mic-says" role="status">
          Listening…
        </span>
      )}
      {setup && <VoiceSetup onClose={() => setSetup(false)} onReady={() => void listen()} />}
    </>
  );
}
