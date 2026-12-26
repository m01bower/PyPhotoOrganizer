The **Import** tab at the top (or `Ctrl+I`) has four parts down the left: **New import**, **Importing** while one runs, **Waiting for approval** and **Import history**. Below them are **Checked-out photos** and **Move over from PyPhotoOrganizer 2.x…**.

## Start an import

1. Under **Import from**, add a source once: **Add camera, card or phone…** or **Add folder…**. It stays on the list for next time.
2. Tick the sources to import from. Each is checked for new photos only. An import is one-time: to look at a source again, tick it and import again (only new photos come in). To have a folder looked at by itself, watch it under **Utilities › Watched folders**.
3. Look at **Ready to import** on the right: how many go straight into the archive, how many wait for your approval, and how many are already in the archive.
4. Choose **Copy** or **Move** under Originals, and a speed.
5. Press the import button, or `Ctrl+Enter`.

## What the choices mean

- **Copy or Move:** what happens to the files you import from. See [Copy or Move: your originals](#copy-or-move).
- **Speed:** **Background** uses about a quarter of the computer's cores, **Normal** about half, **Full** every core but one.
- **Whose photos:** the person the source's photos belong to. See [People and whose photos](#people).
- **Wait for my approval:** that source's photos are kept aside until you approve them. Turn it on once in **Settings › Features**; then tick it for each source you want to look over. See [Waiting for approval](#import-waiting).
- **Becomes an album:** tick **Make an album from its folders** when the source is a folder tree you use to find things, such as My Homes › Spain, NH, Boston or Xmas › 2025, 2024, 2023. On disk, every photo still goes into the date folders; the tree lives on as an album and as tags.
  - The source becomes one album with its name. Open it on the Albums tab and its folders are there as a tree, just as on your drive: open and close each folder with its arrow, and click a folder to see its photos.
  - Each photo is tagged with its folder path from the top folder: My Homes|NH, Xmas|2025. Search for "My Homes/NH" to find that folder only. Search for "NH" and each NH is suggested with its whole path (My Homes › NH, Paintball › NH), so you can pick the one you mean.
  - It is off until you tick it. Leave it off for a part of an old archive in year, month and day folders: then no album is made and no folder name becomes a tag.
  - The album has the source's name. To change it, click the name under the tick, or type a name in **Add a source**. If another album already has that name, the Import window asks first: add these photos to that album, or choose another name.
  - The album opens in **Folders**: the path at the top (click any level to go back up), a big tile for each folder inside (click one to go in), then the photos in that folder. Switch to **List** at the top to see every photo in one long list, with a bold heading for each folder. The album remembers your choice.
  - To put photos in another folder, drag them onto a folder in the tree on the left, onto a folder tile, or onto a level of the path; or right-click them and choose **Move to album folder…** (a tree like the one on the left: open a folder with its arrow). Only the album changes: where each photo came from is kept, and its tag follows its new folder (Xmas|2025 becomes Xmas|2024). **Undo** takes a move back.
  - Right-click a folder for **New folder here…**, **Rename folder…** and **Remove empty folder**.
  - In Photos, click the album in the sidebar and its folders open under it; click a folder to see its photos, or drag photos from the grid onto it.
  - Importing the same source again adds the new photos to the same album, and keeps the photos you moved where you put them.
  - Your choice is remembered for the source's next import.
- **What to skip:** folders with certain names (such as thumb*), videos, and files smaller than a size you choose. The size is kept for next time; type 0 to skip no file for its size. Tiny pictures (under 400 pixels along the long side) and icons are still left out unless a camera took them. Small pictures (under 800 pixels along the long side) are imported, and **Needs review › Small pictures** asks whether to keep each one or delete it. Change these sizes in **Settings › Import**. Files that are not photos or videos are always skipped, and so are RAW files for now. Each skipped file is listed in Import history.

## Photos already in the archive

A photo that is already in the archive is not copied again. Any details it brings that the archive lacks, such as a place or a caption, are added to the photo already there. When the same file is found twice in one import, the best copy is kept.

## Live Photos

An iPhone's Live Photo is two files, a picture and a short clip. The app counts it as one photo everywhere; only **Every file** in Import history lists both files.

## Companion files

Some apps keep a companion file beside a photo, with the same name and its own ending: .xmp, .myb, .aae, .json and others. The import reads the details in each one and keeps what it needs with its photo. No companion file is ever copied into the archive: the archive holds your photos and videos only.

- Small companion files, such as most .xmp and .aae files, are kept whole inside the app's database.
- Of a large one, only the part with the details is kept. Mylio's .myb, for example, holds the photo again, the iPhone's edited copy and a Live Photo's video; only the iPhone's edit notes are kept, and the photo's Details say what was left out, such as "3 pictures, 8.8 MB, not kept".
- Dates and keywords in a companion file count as evidence for the photo, like the ones in the photo itself. The time an iPhone edit was made is never taken as the date the photo was taken.

## Photos edited on an iPhone

An iPhone keeps the original photo and notes its edits beside it (an .aae file, or inside a .myb). The import turns those notes into this app's own edits, marked **From iPhone**: the turn, the crop and the straightening. The original file is never changed. Looks such as Vivid are only noted: the photo's Details say "Edited on iPhone: Vivid". When there are no edit notes, the iPhone's edited copy is compared with the original to find the turn and the crop.

The iPhone's edited copies (IMG_E1234 files, and the edited picture in a .myb) are not imported as photos. The import's message counts them as "iPhone edited copies, used for the edits".

Importing the same photos again reads their edit notes again. When a photo was edited again on the iPhone, only its From iPhone edits are updated, never the edits you made here; the message says "Updated iPhone edits on N photos already in your archive". When the iPhone and you both changed the same thing (the crop, the straightening or the turn), nothing is changed: the photo goes to **Needs review**, which asks whether to use the iPhone's edit or keep yours.

The companion files in the folder you imported from are never deleted, even with Move.

## While it runs

**Pause** stops for now and **Resume** carries on. **Stop** ends it after the files in hand; everything already copied stays. An import cut off by a restart can be resumed from **Importing**.
