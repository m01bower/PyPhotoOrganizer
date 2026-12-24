/**
 * Set up voice typing (CC-092): the first press of a microphone, or Settings › General › Voice typing.
 * Says in plain words what is downloaded, from where, and that the voice never leaves the computer; offers
 * the two sizes (the one for this computer chosen), downloads with a progress bar, and can be cancelled
 * (the next try goes on where it stopped).
 */
import { Download, Mic } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { JobStatus, VoiceModelSize, VoiceTyping } from "../api/types";
import { Modal } from "../components/Dialogs";
import { jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { readVoiceTyping, sizeMB } from "./status";
import "./voice.css";

const ABOUT: Record<VoiceModelSize, string> = {
  quick: "Quick: fast on any computer. Good for search words and short titles.",
  better: "Better with names: catches names and quiet speech better. Slower on an older computer.",
};

export function VoiceSetup({ onClose, onReady }: { onClose: () => void; onReady?: () => void }) {
  const { notify } = useNotices();
  const [v, setV] = useState<VoiceTyping | null>(null);
  const [size, setSize] = useState<VoiceModelSize | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [jobId, setJobId] = useState<number | null>(null);
  const [trouble, setTrouble] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => () => void (alive.current = false), []);

  const follow = async (id: number) => {
    setJobId(id);
    const end = await waitForJob(id, 400, (s) => alive.current && setJob(s));
    const now = await readVoiceTyping().catch(() => null);
    if (!alive.current) return;
    setJobId(null);
    setJob(null);
    if (end.state === "succeeded" && now?.installed) {
      notify("Voice typing is ready. Press the microphone in a box (or Ctrl+M), speak, and pause.", "done");
      onClose();
      onReady?.();
    } else if (end.state === "cancelled") {
      setTrouble("The download was stopped. Download again to go on from where it stopped.");
    } else {
      const why = jobFailures(end)[0];
      setTrouble(`The download did not finish${why ? `: ${why}` : "."} Check the internet connection and try again.`);
    }
  };

  useEffect(() => {
    readVoiceTyping()
      .then((got) => {
        if (!alive.current) return;
        setV(got);
        setSize(got.installed === "quick" ? "better" : got.installed === "better" ? "quick" : got.recommended);
        if (got.download_job_id !== null) void follow(got.download_job_id);
      })
      .catch((e) => setTrouble(e instanceof ApiCallError ? e.plain : "Voice typing could not be checked."));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const download = async () => {
    if (!size) return;
    setTrouble(null);
    try {
      await follow(await call("voice/start_voice_model_download", { size }));
    } catch (e) {
      setTrouble(e instanceof ApiCallError ? e.plain : "The download could not start.");
    }
  };
  const stop = () => jobId !== null && void call("jobs/cancel_job", { job_id: jobId }).catch(() => undefined);
  const chosen = v?.options.find((o) => o.size === size);
  const busy = jobId !== null;
  return (
    <Modal
      title="Voice typing"
      onClose={() => {
        if (busy) notify("The download goes on in the background. Press the microphone again when it is done.", "info");
        onClose();
      }}
      className="voice-setup"
      foot={
        busy ? (
          <button className="btn" onClick={stop}>
            Stop the download
          </button>
        ) : (
          <>
            <button className="btn ghost" onClick={onClose}>
              Not now
            </button>
            <button className="btn primary" onClick={() => (v && !v.can_run ? notify(v.why_not ?? "Voice typing cannot run here.", "warn") : void download())}>
              <Download size={15} aria-hidden="true" /> {chosen ? `Download (${sizeMB(chosen.size_bytes)})` : "Download"}
            </button>
          </>
        )
      }
    >
      <p className="big-text">
        <Mic size={18} aria-hidden="true" /> Speak instead of typing: press the microphone in a box, say the words, and pause. The words appear in the box for you to check; nothing is searched or saved until you press Enter.
      </p>
      {v && !v.can_run ? (
        <p className="voice-warn">{v.why_not}</p>
      ) : (
        <>
          <p>
            Voice typing needs a speech model{chosen ? `, ${sizeMB(chosen.size_bytes)}` : ""}, downloaded once from {chosen?.host ?? "huggingface.co"}. It runs on this computer; your voice never leaves it and is never kept. It understands English.
          </p>
          {v?.installed && <p className="muted">The {v.installed === "quick" ? "quick" : "better"} model is on this computer now; the one you download takes its place.</p>}
          <div className="voice-choices" role="radiogroup" aria-label="Model size">
            {(v?.options ?? []).map((o) => (
              <label key={o.size} className={`voice-choice${size === o.size ? " on" : ""}`}>
                <input type="radio" name="voice-size" checked={size === o.size} onChange={() => setSize(o.size)} />
                <span>
                  {ABOUT[o.size]} ({sizeMB(o.size_bytes)})
                  {o.size === v?.recommended && <span className="muted small"> · suggested for this computer</span>}
                </span>
              </label>
            ))}
          </div>
        </>
      )}
      {busy && (
        <div className="voice-progress">
          <progress max={job?.progress_total ?? 1} value={job?.progress_total ? job.progress_done : undefined} aria-label="Download progress" />
          <span className="muted small">{job?.progress_total ? `${Math.floor((100 * job.progress_done) / job.progress_total)}%` : "Starting…"}</span>
        </div>
      )}
      {trouble && <p className="voice-warn">{trouble}</p>}
      <p className="muted small">Whisper by OpenAI, run by whisper.cpp; both MIT licence. Settings › General › Voice typing shows it and can remove it.</p>
    </Modal>
  );
}
