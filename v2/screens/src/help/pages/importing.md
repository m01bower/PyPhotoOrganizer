The **Import** tab at the top (or `Ctrl+I`) has four parts down the left: **New import**, **Importing** while one runs, **Waiting for approval** and **Import history**. Below them are **Checked-out photos** and **Move over from PyPhotoOrganizer 2.x…**.

## Start an import

1. Under **Import from**, add a source once: **Add camera, card or phone…** or **Add folder…**. It stays on the list for next time.
2. Tick the sources to import from. Each is checked for new photos only.
3. Look at **Ready to import** on the right: how many go straight into the archive, how many wait for your approval, and how many are already in the archive.
4. Choose **Copy** or **Move** under Originals, and a speed.
5. Press the import button, or `Ctrl+Enter`.

## What the choices mean

- **Copy or Move:** what happens to the files you import from. See [Copy or Move: your originals](#copy-or-move).
- **Speed:** **Background** uses about a quarter of the computer's cores, **Normal** about half, **Full** every core but one.
- **Whose photos:** the person the source's photos belong to. See [People and whose photos](#people).
- **Review first:** that source's photos wait in staging until you approve them. See [Waiting for approval](#import-waiting).
- **Becomes an album:** the source's folders become an album and searchable tags. On disk, every photo still goes into the date folders.
- **What to skip:** folders with certain names (such as thumb*), videos, and files smaller than a size you choose. Files that are not photos or videos are always skipped, and so are RAW files for now. Each skipped file is listed in Import history.

## Photos already in the archive

A photo that is already in the archive is not copied again. Any details it brings that the archive lacks, such as a place or a caption, are added to the photo already there. When the same file is found twice in one import, the best copy is kept.

## Companion files

Some apps keep a companion file beside a photo, with the same name and its own ending: .xmp, .myb, .aae, .json and others. The import keeps each one with its photo and reads the details in it.

- Large companion files, such as .myb, are copied into the archive beside their photo and renamed to match it. When the photo is moved or renamed later, they go with it.
- Small ones, such as most .xmp files, are kept inside the app's database.

The companion files in the folder you imported from are never deleted, even with Move.

## While it runs

**Pause** stops for now and **Resume** carries on. **Stop** ends it after the files in hand; everything already copied stays. An import cut off by a restart can be resumed from **Importing**.
