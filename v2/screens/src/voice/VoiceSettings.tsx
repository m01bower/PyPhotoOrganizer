/** Settings › General › Voice typing (CC-092): which speech model is on this computer, its size, Remove. */
import { useState } from "react";
import { call } from "../api/client";
import { Row, Section } from "../settings/parts";
import { useNotices } from "../state/notices";
import { setVoiceTyping, sizeMB, useVoiceTyping } from "./status";
import { VoiceSetup } from "./VoiceSetup";

export function VoiceTypingSection() {
  const v = useVoiceTyping();
  const { notify, fail } = useNotices();
  const [setup, setSetup] = useState(false);
  const model = v?.options.find((o) => o.size === v.installed);
  const remove = async () => {
    try {
      setVoiceTyping(await call("voice/remove_voice_model", {}));
      notify("The speech model was removed from this computer. Press a microphone to download it again.", "done");
    } catch (e) {
      fail(e, "Removing the speech model");
    }
  };
  return (
    <Section title="Voice typing" note="Speak instead of typing: the microphone in the search box, Title, Caption and Tags (or Ctrl+M in the box). It runs on this computer; your voice never leaves it.">
      {!v ? (
        <p className="muted">Loading…</p>
      ) : !v.can_run ? (
        <Row label="Not available" note={v.why_not ?? undefined}>
          <span />
        </Row>
      ) : model ? (
        <Row label={`Ready: ${model.name}`} note={`The speech model is on this computer (${sizeMB(model.size_bytes)}). ${v.language} only.`}>
          <button className="btn" onClick={() => setSetup(true)}>
            Change size…
          </button>
          <button className="btn" onClick={() => void remove()}>
            Remove
          </button>
        </Row>
      ) : (
        <Row label={v.download_job_id !== null ? "Downloading the speech model" : "Not set up"} note="A speech model is downloaded once, the first time it is used.">
          <button className="btn primary" onClick={() => setSetup(true)}>
            {v.download_job_id !== null ? "Show the download" : "Set up voice typing…"}
          </button>
        </Row>
      )}
      {setup && <VoiceSetup onClose={() => setSetup(false)} />}
    </Section>
  );
}
