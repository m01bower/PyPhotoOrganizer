/** Whether voice typing is set up on this computer (voice/get_voice_typing), read once and shared by every
 * microphone; read again after a download or Remove. */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { VoiceTyping } from "../api/types";

let known: VoiceTyping | null = null;
const listeners = new Set<(v: VoiceTyping | null) => void>();

export async function readVoiceTyping(): Promise<VoiceTyping> {
  const v = await call("voice/get_voice_typing", {});
  setVoiceTyping(v);
  return v;
}

export function setVoiceTyping(v: VoiceTyping | null): void {
  known = v;
  listeners.forEach((l) => l(v));
}

/** For tests: forget what was read. */
export function forgetVoiceTyping(): void {
  known = null;
}

export function useVoiceTyping(): VoiceTyping | null {
  const [v, setV] = useState(known);
  useEffect(() => {
    listeners.add(setV);
    if (!known) readVoiceTyping().catch(() => undefined);
    return () => void listeners.delete(setV);
  }, []);
  return v;
}

export const sizeMB = (bytes: number) => `about ${Math.round(bytes / 1_000_000)} MB`;
