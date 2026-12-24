Speak instead of typing. A small microphone sits at the end of the search box at the top, the **Title** and **Caption** boxes, and the box where you type a tag.

## How to use it

1. Click the microphone (or press `Ctrl+M` while you are typing in the box). It turns red and says **Listening…**.
2. Say the words, such as "Grandma at the beach in Cape Cod".
3. Pause. After about a second and a half of quiet it stops by itself; you can also click the microphone again (or `Ctrl+M`).
4. The words appear in the box, where the cursor was. Check them and fix anything by typing. Nothing is searched or saved until you press `Enter`, as when you type.

`Esc` while it is listening stops it and writes nothing. If nothing was said, it stops after about eight seconds and says so. One go can be up to 30 seconds.

## The first time

The first time you press a microphone, the app asks to download a speech model, once:

- **Quick** (about 60 MB): fast on any computer. Good for search words and short titles.
- **Better with names** (about 190 MB): catches names and quiet speech better; slower on an older computer.

The one suggested for your computer is chosen. The download comes from huggingface.co, shows its progress and can be stopped; the next time it goes on from where it stopped. It is checked before it is used.

## Private by design

The words are worked out on this computer by Whisper (made by OpenAI, run by whisper.cpp; both free, MIT licence). Your voice is never sent over the internet and never kept: the sound is thrown away as soon as the words come back. Voice typing understands English.

## Settings

**Settings › General › Voice typing** shows which model is on this computer and its size. **Change size…** downloads the other one (it takes the place of the first); **Remove** deletes it.

## If it does not work

- "No microphone was found": plug one in or turn it on, then try again.
- "The app was not allowed to use the microphone": another program may hold it; check the computer's sound settings.
- Words come out wrong: speak a little slower and closer to the microphone, or download **Better with names**.

Windows and Mac have their own dictation too (Windows: `Windows key + H`; Mac: press the `Fn` or microphone key twice), which works in any box. On Linux, this microphone is the way.
