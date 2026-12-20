PyPhotoOrganizer 3.0 copies your photos from cameras, cards, phones and folders into one archive, sorted by date, with each photo kept once.

## 1. Set up your folders

The first time the app starts, it shows **Set up your folders**. It asks for one **base folder** and suggests one, such as `PyPhotoOrganizer` in your home folder (or on the disk of this computer with the most free room). Four folders are made inside it:

| Folder | What it holds |
|---|---|
| **PhotoVault** | Your photos, in year, month and day folders, such as 2019/06/14. A photo whose day is not known goes into a 00 folder, such as 1987/08/00. |
| **VideoVault** | Your videos, kept apart from the photos. |
| **PhotoRevisions** | The earlier file of a photo when it is changed, such as turned for good or replaced by a better copy. |
| **DeletedVault** | Photos you delete, kept until you empty it, so a delete can be undone. |

The **Database**, the catalogue of your library (dates, albums, marks and the rest), is kept apart from the photos: by default in its own visible folder **beside** the base folder, named after it with -DB (such as `PyPhotoOrganizer-DB` beside `PyPhotoOrganizer` in your home folder). Then deleting, renaming or syncing the photo folder never takes the database with it. You can choose another place, such as a fast disk while the photos go on a big one. Inside the base folder is allowed, with a warning; inside a photo folder never is: cleaning, moving or syncing photos could damage it. For the same reason it is never put on a network share, on a disk that can be unplugged (a USB disk), on a disk formatted for Windows (NTFS, exFAT or FAT, on Linux), or in a folder a sync app looks after (Dropbox, OneDrive, Google Drive, Mylio and the like). The photo folders may go on any of those disks. After **Set up and start** the app closes and opens again once to move it there; the copy is checked before it is used.

If the suggestion suits you, just press **Set up and start**. That is all.

To choose another base folder, type its full path or press **Choose…**. The full path of each of the four folders is shown before anything is made, with the free room on its disk.

**Change names or places** lets you rename any of the four, or put one (or the database) somewhere else with **Put it somewhere else…**, such as VideoVault on another disk. **Back inside the base folder** undoes that.

Before anything is made, each folder is checked:

- A folder that is not there yet is made.
- A folder that is there and empty is used.
- A folder that already holds files is used only if you say so: the app asks "PhotoVault already has 1,234 files in it" with **Use it anyway** or **Choose another**. Nothing there is moved or deleted.
- A folder that cannot be written to, is on a network share, is inside another of the four, or is the same folder as another is refused, and the screen says why.

If a folder cannot be made, nothing is set up and the screen says why. Nothing goes to a different place without asking.

**Not now: look around first** goes to the photos without setting up; nothing can be imported until you do. The **Getting started** card and the Import window offer **Set up my folders…** again.

> Afterwards, Settings › Archive and disks lists the four folders with their places. See [Settings › Archive and disks](#archive-disks). If a folder is missing (a disk not plugged in), an import does not start: it says which folder is not there, so you can connect the disk or choose its place.

### If you rename or move the base folder

When the app starts and a folder is not where it was (you renamed `PyPhotoOrganizer`, moved it to another disk, or the disk is not connected), it shows **We can't find your folders** before the photos, with where each folder was.

- Press **Find it…** and choose the folder that holds them now (or the folder above it). All four are found at once and listed with where they are; press **Use these folders**.
- Each folder is recognised by a small note the app keeps in it (`.pyphotoorganizer-folder.json`) or by your photos in it, so a different folder with the same name is never taken by mistake.
- A folder you had put somewhere else on its own is found too when it is inside the folder you chose. If not, it is the only one still listed: press **Find it…** beside it.
- Nothing is moved, made or changed on your disk. **Try again** looks once more (after you plug in a disk); **Not now** goes to the photos.

## 2. Your first import

1. Click the **Import** tab at the top, or press `Ctrl+I`.
2. Under **Import from**, choose **Add camera, card or phone…** or **Add folder…**.
3. Tick the sources to import from. On the right, **Ready to import** counts the new photos.
4. Choose **Copy** (your originals stay where they are) or **Move**. See [Copy or Move: your originals](#copy-or-move).
5. Press the import button, or `Ctrl+Enter`.

You can close the Import window while it works and carry on in Photos. The **Import** tab shows how far it is.

## 3. Look at your photos

**Photos** is the main window: folders and albums on the left, the photos in the middle, the details of the chosen photo on the right. See [Photos: the main window](#photo-review).
