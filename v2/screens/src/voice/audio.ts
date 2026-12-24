/**
 * Voice typing's sound (CC-092): the microphone, recorded as plain samples, made into the short WAV the
 * engine turns into words. Nothing is saved: the samples live in memory until the words come back.
 *
 * - startRecording: asks for the microphone only (never the camera), listens, and ends by itself after a
 *   pause once something was said (PAUSE_MS), when nothing is said at all (NOTHING_MS), or at MOST_MS.
 * - toWav: the samples, made 16,000 a second, as 16-bit PCM in a WAV, base64.
 */
export const RATE = 16_000;
export const PAUSE_MS = 1500;
export const NOTHING_MS = 8000;
export const MOST_MS = 30_000;
/** Louder than this (root mean square, full scale 1) counts as speaking. */
export const SPEAKING = 0.015;

export type Ended = "stopped" | "pause" | "nothing" | "longest";

export interface Recording {
  /** End it now; resolves with the samples (at RATE) and why it ended. */
  stop: () => Promise<{ samples: Float32Array; ended: Ended }>;
  /** End it and throw the sound away. */
  cancel: () => void;
  /** Resolves when it ends by itself (a pause, nothing said, too long). */
  ended: Promise<Ended>;
}

/** Why the microphone could not be used, in plain words. */
export function micTrouble(e: unknown): string {
  const name = (e as { name?: string })?.name ?? "";
  if (name === "NotAllowedError" || name === "SecurityError") return "The app was not allowed to use the microphone. Check that no other program holds it, and the computer's sound settings.";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "No microphone was found. Plug one in (or turn it on) and try again.";
  if (name === "NotReadableError") return "The microphone is in use by another program, or the computer could not open it.";
  return "The microphone could not be used on this computer.";
}

/** Root mean square of a block of samples. */
export function loudness(block: Float32Array): number {
  let sum = 0;
  for (let i = 0; i < block.length; i++) sum += block[i] * block[i];
  return block.length ? Math.sqrt(sum / block.length) : 0;
}

/** Samples at `from` per second, made `RATE` per second (straight-line between neighbours). */
export function resample(input: Float32Array, from: number): Float32Array {
  if (from === RATE) return input;
  const out = new Float32Array(Math.floor((input.length * RATE) / from));
  const step = from / RATE;
  for (let i = 0; i < out.length; i++) {
    const x = i * step;
    const a = Math.floor(x);
    const b = Math.min(a + 1, input.length - 1);
    out[i] = input[a] + (input[b] - input[a]) * (x - a);
  }
  return out;
}

/** The samples (at RATE) as a 16-bit mono WAV file, base64. */
export function toWav(samples: Float32Array): string {
  const bytes = new Uint8Array(44 + samples.length * 2);
  const v = new DataView(bytes.buffer);
  const text = (at: number, s: string) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  v.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // one channel
  v.setUint32(24, RATE, true);
  v.setUint32(28, RATE * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  text(36, "data");
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, samples[i])) * 0x7fff, true);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Start listening. `onLevel` hears the loudness about 10 times a second (for the moving ring). */
export async function startRecording(onLevel?: (level: number) => void): Promise<Recording> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }, video: false });
  const context = new AudioContext();
  if (context.state === "suspended") await context.resume().catch(() => undefined); // started without a click (after a download)
  const source = context.createMediaStreamSource(stream);
  // ScriptProcessor: old but everywhere, and needs no extra file (an audio worklet would be loaded from a URL)
  const tap = context.createScriptProcessor(4096, 1, 1);
  const blocks: Float32Array[] = [];
  const began = Date.now();
  let lastSpoken = 0;
  let done = false;
  let endWith: (e: Ended) => void = () => undefined;
  const ended = new Promise<Ended>((r) => (endWith = r));
  const finish = (why: Ended) => {
    if (done) return;
    done = true;
    tap.disconnect();
    source.disconnect();
    stream.getTracks().forEach((t) => t.stop());
    void context.close();
    endWith(why);
  };
  tap.onaudioprocess = (e) => {
    if (done) return;
    const block = new Float32Array(e.inputBuffer.getChannelData(0));
    blocks.push(block);
    const level = loudness(block);
    onLevel?.(level);
    const now = Date.now();
    if (level >= SPEAKING) lastSpoken = now;
    if (lastSpoken && now - lastSpoken > PAUSE_MS) finish("pause");
    else if (!lastSpoken && now - began > NOTHING_MS) finish("nothing");
    else if (now - began > MOST_MS) finish("longest");
  };
  source.connect(tap);
  tap.connect(context.destination); // a processor runs only when connected; it writes silence
  const samples = () => {
    const all = new Float32Array(blocks.reduce((n, b) => n + b.length, 0));
    let at = 0;
    for (const b of blocks) {
      all.set(b, at);
      at += b.length;
    }
    blocks.length = 0;
    return resample(all, context.sampleRate);
  };
  return {
    ended,
    stop: async () => {
      finish("stopped");
      const why = await ended;
      return { samples: samples(), ended: why };
    },
    cancel: () => {
      finish("stopped");
      blocks.length = 0;
    },
  };
}
