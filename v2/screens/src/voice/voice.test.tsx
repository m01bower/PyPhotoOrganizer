/** Voice typing (CC-092): words put in at the cursor, the WAV the engine gets, the microphone in the boxes
 * (first press offers the download; speak, pause, the words appear; nothing is submitted), Settings' line. The
 * microphone itself is faked: tests never record. */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { VoiceTyping } from "../api/types";
import { TopBar } from "../components/TopBar";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { loudness, micTrouble, resample, RATE, toWav } from "./audio";
import { forgetVoiceTyping } from "./status";
import { putSpoken } from "./words";

const rec = vi.hoisted(() => ({
  fail: null as null | { name: string },
  end: null as null | ((why: string) => void),
  cancelled: 0,
  samples: new Float32Array(16_000).fill(0.2),
}));
vi.mock("./audio", async (real) => ({
  ...(await real<typeof import("./audio")>()),
  startRecording: vi.fn(async () => {
    if (rec.fail) throw rec.fail;
    let endWith: (why: string) => void = () => undefined;
    const ended = new Promise<string>((r) => (endWith = r));
    rec.end = endWith;
    return {
      ended,
      stop: async () => {
        endWith("stopped");
        return { samples: rec.samples, ended: await ended };
      },
      cancel: () => {
        rec.cancelled++;
        endWith("stopped");
      },
    };
  }),
}));

describe("words go in at the cursor", () => {
  it("adds spaces only where needed and drops the last full stop in one-line boxes", () => {
    expect(putSpoken("", "Grandma at the beach.", 0, 0)).toEqual({ value: "Grandma at the beach", cursor: 20 });
    expect(putSpoken("beach", "Cape Cod.", 5, 5)).toEqual({ value: "beach Cape Cod", cursor: 14 });
    expect(putSpoken("At the  party", "Anna", 7, 7).value).toBe("At the Anna party");
    expect(putSpoken("Hello world", "there", 6, 11).value).toBe("Hello there");
    expect(putSpoken("We went.", "It rained.", 8, 8, true).value).toBe("We went. It rained.");
    expect(putSpoken("abc", "  ", 3, 3)).toEqual({ value: "abc", cursor: 3 });
    expect(putSpoken("photos, 1985", "beach", 0, 0).value).toBe("beach photos, 1985");
  });
});

describe("the sound the engine gets", () => {
  it("is a 16 kHz, 16-bit, one-channel WAV", () => {
    const raw = Uint8Array.from(atob(toWav(new Float32Array([0, 0.5, -1, 2]))), (c) => c.charCodeAt(0));
    const v = new DataView(raw.buffer);
    expect(String.fromCharCode(...raw.slice(0, 4))).toBe("RIFF");
    expect([v.getUint16(22, true), v.getUint32(24, true), v.getUint16(34, true), v.getUint32(40, true)]).toEqual([1, RATE, 16, 8]);
    expect([v.getInt16(44, true), v.getInt16(46, true), v.getInt16(48, true), v.getInt16(50, true)]).toEqual([0, 16383, -32767, 32767]);
  });
  it("is made 16,000 a second, and its loudness is measured", () => {
    expect(resample(new Float32Array(48_000), 48_000)).toHaveLength(16_000);
    const same = new Float32Array([1, 2]);
    expect(resample(same, RATE)).toBe(same);
    expect(loudness(new Float32Array([0.5, -0.5]))).toBeCloseTo(0.5);
    expect(loudness(new Float32Array())).toBe(0);
  });
  it("says plainly why the microphone could not be used", () => {
    expect(micTrouble({ name: "NotFoundError" })).toMatch(/No microphone was found/);
    expect(micTrouble({ name: "NotAllowedError" })).toMatch(/not allowed/);
    expect(micTrouble({ name: "NotReadableError" })).toMatch(/in use/);
    expect(micTrouble(new Error("x"))).toMatch(/could not be used/);
  });
});

const ready = (installed: VoiceTyping["installed"], job: number | null = null): VoiceTyping => ({
  can_run: true,
  why_not: null,
  installed,
  installed_bytes: installed ? 190_098_681 : null,
  recommended: "better",
  options: [
    { size: "quick", name: "Whisper base (English)", size_bytes: 59_721_011, licence: "MIT", host: "huggingface.co" },
    { size: "better", name: "Whisper small (English)", size_bytes: 190_098_681, licence: "MIT", host: "huggingface.co" },
  ],
  download_job_id: job,
  language: "English",
});

let engine: FakeEngine;
let state: VoiceTyping;
beforeEach(() => {
  forgetVoiceTyping();
  rec.fail = null;
  rec.cancelled = 0;
  rec.samples = new Float32Array(16_000).fill(0.2);
  engine = fakeEngine(3);
  state = ready("better");
  engine.on("voice/get_voice_typing", () => state);
  engine.on("voice/get_spoken_text", () => ({ text: "Grandma at the beach.", heard: true, audio_seconds: 1, seconds_taken: 0.4 }));
  engine.on("filters/find_search_suggestions", () => ({ items: [], next_cursor: "", total: 0 }));
});
afterEach(() => engine.restore());

function bar(onSearch = vi.fn()) {
  render(
    <NoticeProvider>
      <TopBar active="photos" onPlace={vi.fn()} onSettings={vi.fn()} onHelp={vi.fn()} onSearch={onSearch} onPick={vi.fn()} />
      <NoticeArea />
    </NoticeProvider>,
  );
  return screen.getByRole("textbox", { name: /Search photos/ }) as HTMLInputElement;
}

describe("the microphone in the search box", () => {
  it("listens, and after a pause puts the words in the box without searching", async () => {
    const onSearch = vi.fn();
    const box = bar(onSearch);
    fireEvent.change(box, { target: { value: "beach" } });
    fireEvent.click(screen.getByRole("button", { name: "Speak the search words (Ctrl+M)" }));
    await screen.findByText("Listening…");
    expect(screen.getByRole("button", { name: "Stop listening and write the words" })).toHaveAttribute("aria-pressed", "true");
    await act(async () => rec.end!("pause"));
    await waitFor(() => expect(box.value).toBe("beach Grandma at the beach"));
    expect(onSearch).not.toHaveBeenCalled();
    const sent = engine.callsTo("voice/get_spoken_text")[0].audio as string;
    expect(atob(sent).slice(0, 4)).toBe("RIFF");
    expect(document.activeElement).toBe(box);
  });

  it("Ctrl+M in the box starts and stops it; Esc throws the sound away", async () => {
    const box = bar();
    box.focus();
    fireEvent.keyDown(box, { key: "m", ctrlKey: true });
    await screen.findByText("Listening…");
    fireEvent.keyDown(box, { key: "Escape" });
    await waitFor(() => expect(screen.queryByText("Listening…")).toBeNull());
    expect(rec.cancelled).toBe(1);
    expect(engine.callsTo("voice/get_spoken_text")).toHaveLength(0);
    fireEvent.keyDown(box, { key: "M", ctrlKey: true });
    await screen.findByText("Listening…");
    fireEvent.keyDown(box, { key: "m", ctrlKey: true });
    await waitFor(() => expect(box.value).toBe("Grandma at the beach"));
  });

  it("nothing heard is said plainly and the box stays as it was", async () => {
    engine.on("voice/get_spoken_text", () => ({ text: "", heard: false, audio_seconds: 1, seconds_taken: 0.1 }));
    const box = bar();
    fireEvent.click(screen.getByRole("button", { name: /Speak the search words/ }));
    await screen.findByText("Listening…");
    await act(async () => rec.end!("pause"));
    expect(await screen.findByText(/Nothing was heard/)).toBeInTheDocument();
    expect(box.value).toBe("");
  });

  it("no microphone: says so, and asks for nothing", async () => {
    rec.fail = { name: "NotFoundError" };
    bar();
    fireEvent.click(screen.getByRole("button", { name: /Speak the search words/ }));
    expect(await screen.findByText(/No microphone was found/)).toBeInTheDocument();
    expect(engine.callsTo("voice/get_spoken_text")).toHaveLength(0);
  });

  it("the first press offers the download, with sizes and where it comes from; when done it listens", async () => {
    state = ready(null);
    let polls = 0;
    engine.on("voice/start_voice_model_download", () => 77);
    engine.on("jobs/get_job", () => {
      polls++;
      if (polls >= 2) state = ready("better");
      return { job_id: 77, type: "voice_model_download", state: polls >= 2 ? "succeeded" : "running", progress_done: 50, progress_total: 100, message: null, result: null, errors: [], created: "", started: null, finished: null };
    });
    bar();
    fireEvent.click(screen.getByRole("button", { name: /Speak the search words/ }));
    const dialog = await screen.findByRole("dialog", { name: "Voice typing" });
    expect(dialog).toHaveTextContent("downloaded once from huggingface.co");
    expect(dialog).toHaveTextContent("your voice never leaves it");
    expect(screen.getByRole("radio", { name: /Better with names/ })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: /Quick/ }));
    fireEvent.click(screen.getByRole("button", { name: "Download (about 60 MB)" }));
    await waitFor(() => expect(engine.callsTo("voice/start_voice_model_download")).toEqual([{ size: "quick" }]));
    await screen.findByText("Listening…", undefined, { timeout: 3000 });
    expect(screen.queryByRole("dialog", { name: "Voice typing" })).toBeNull();
  });

  it("a download can be stopped", async () => {
    state = ready(null, 5);
    engine.on("jobs/get_job", (p) => ({ job_id: p.job_id, type: "voice_model_download", state: engine.callsTo("jobs/cancel_job").length ? "cancelled" : "running", progress_done: 10, progress_total: 100, message: null, result: null, errors: [], created: "", started: null, finished: null }));
    engine.on("jobs/cancel_job", () => ({}));
    bar();
    fireEvent.click(screen.getByRole("button", { name: /Speak the search words/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop the download" }));
    expect(await screen.findByText(/go on from where it stopped/, undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(engine.callsTo("jobs/cancel_job")).toEqual([{ job_id: 5 }]);
  });
});

describe("Title and caption, and tags", () => {
  it("a caption keeps its full stop; the box keeps the focus so nothing is saved half-way", async () => {
    const { TitleDialog } = await import("../components/TitleCaption");
    render(
      <NoticeProvider>
        <TitleDialog ids={[1]} onClose={vi.fn()} onDone={vi.fn()} />
      </NoticeProvider>,
    );
    const caption = screen.getByLabelText("Caption") as HTMLTextAreaElement;
    caption.focus();
    const mic = screen.getByRole("button", { name: /Speak the caption/ });
    expect(fireEvent.mouseDown(mic)).toBe(false); // the press does not take the focus
    fireEvent.click(mic);
    await screen.findByText("Listening…");
    await act(async () => rec.end!("pause"));
    await waitFor(() => expect(caption.value).toBe("Grandma at the beach."));
    expect(engine.callsTo("ratings/set_photo_text")).toHaveLength(0);
  });

  it("a tag is spoken into the tag box", async () => {
    const { TagField } = await import("../components/TagDialog");
    engine.on("ratings/list_tags", () => ({ items: [], next_cursor: "", total: 0 }));
    function Holder() {
      const [tags, setTags] = useState<string[]>([]);
      return <TagField chosen={tags} onChange={setTags} />;
    }
    render(
      <NoticeProvider>
        <Holder />
      </NoticeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Speak the tag/ }));
    await screen.findByText("Listening…");
    await act(async () => rec.end!("pause"));
    await waitFor(() => expect((screen.getByLabelText("Tag to add") as HTMLInputElement).value).toBe("Grandma at the beach"));
  });
});

describe("Settings › General › Voice typing", () => {
  it("shows the model and removes it", async () => {
    const { VoiceTypingSection } = await import("./VoiceSettings");
    engine.on("voice/remove_voice_model", () => (state = ready(null)));
    render(
      <NoticeProvider>
        <VoiceTypingSection />
      </NoticeProvider>,
    );
    expect(await screen.findByText("Ready: Whisper small (English)")).toBeInTheDocument();
    expect(screen.getByText(/about 190 MB\). English only/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("Not set up")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set up voice typing…" })).toBeInTheDocument();
  });

  it("a build without voice typing says why", async () => {
    const { VoiceTypingSection } = await import("./VoiceSettings");
    state = { ...ready(null), can_run: false, why_not: "This copy of the app was built without voice typing." };
    render(
      <NoticeProvider>
        <VoiceTypingSection />
      </NoticeProvider>,
    );
    expect(await screen.findByText("This copy of the app was built without voice typing.")).toBeInTheDocument();
  });
});
