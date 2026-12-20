The **Utilities** tab at the top right holds the jobs that look after the archive. Choose one on the left to read what it does, then **Run now** or **Schedule…**. A run in progress can be paused or stopped; its last run and result are shown.

## Back up the database

**Back up the database** backs up your whole library: the database and every photo, into the backup folder chosen under **Settings › Backup**.

If no backup folder is chosen yet, the app asks **Where should your backup go?** right there. It suggests a folder named `PyPhotoOrganizer-Backup` on another disk than your photos, if one is connected: keep a second copy on a different disk, so one broken disk can't lose your photos. A place on the same disk as your photos is allowed after a warning. Once you choose, the backup starts. **Later** keeps a reminder in the main window until you choose.

The folder you choose is the backup folder, as it is: the backup is written straight into it, never into another folder inside it. To use a new folder, make it in the folder picker and choose it. If you choose a whole disk, the app offers to make one folder there, **Make the folder PyPhotoOrganizer-Backup here**. A backup made by an earlier version, in a `PyPhotoOrganizer Backup` folder, keeps working where it is.

## Watched folders

Import looks at a folder once. To have the app bring in new photos from a folder by itself (the folder your scanner or phone saves into, or a shared folder others drop photos in), watch it here:

1. Open **Utilities › Watched folders** and click **Add a watched folder…**.
2. Choose for that folder:
   - **Album:** no album, **Add to an album** you pick, or **Make it a folder-tree album**: a folder dropped in (such as `Xmas/2026`) becomes a folder of the album, and its photos get the folder path as a tag.
   - **Originals:** **Copy** leaves the files in the folder. **Move**: files dropped here will be moved into your library and removed from this folder after they're checked. While new photos wait for approval, their files stay in the folder.
   - **Whose photos** they are.
   - **New photos:** **Wait for my approval** (they wait in **Waiting for approval** until you approve them) or **Go straight into the library**.
   - **When:** on the schedule (**Schedule…**), or only when you click **Run now**.
   - **On** or **Paused**: paused keeps every choice.
3. **Run now** looks at every folder that is on. The last run is said in plain words below, such as "12 new photos from 'Xmas/2026' added to Old Bower Pictures › Xmas › 2026", and every run is in **Import history**.

Folders you imported before are not watched until you add them here.

## Check my library

**Check my library** answers one question: is my library all right? Tick what to check, or click **Check all**:

- **Files are safe:** every photo file is in its place and has not been changed or damaged.
- **Your changes are in the files:** dates you accepted, tags and titles are written inside each photo file, so other programs see them too.
- **Live Photos are paired:** each Live Photo still has its short video, and each short video its photo. A short video whose photo was never imported is listed, so you can import the photo.
- **Nothing missing, nothing extra:** every photo has its file, and no file sits in your vault folders that the library does not know.
- **Counts agree:** the numbers beside albums, folders and review lists match what you see when you open them.

It only looks; it runs in the background and can be paused, stopped or scheduled. The report says **All good**, or lists what it found. Where the app can mend something, such as writing a date into its file or counting the albums again, click **Fix it**. Where it cannot, such as a missing file, it says what to do. If the disk with your photos is not plugged in, it says so once, instead of calling every photo missing.

## The utilities

- **Import:** Import (on a schedule), Watched folders, Import logs.
- **Archive maintenance:** Check my library, Find similar photos, Rename archive files, Rebuild thumbnails, Remove old change history (it saves the old record to a file first), Refresh smart albums.
- **Dates and places:** Write changes to files (dates, tags, ratings, places and edits waiting in the database), Location suggestions.
- **Export and backup:** Back up the database, Refresh all exports.
- **Advanced:** Apply rotations. **WARNING:** it makes a new copy of each photo with the turn drawn in; most people never need it. It asks first. To send turned or straightened photos to a photo frame or a website, use **Export** instead: the export draws the turn and the straightening into the copy and leaves your photos as they are.

## Schedules

**Schedules** at the foot of the list shows every schedule in one place, and whether the scheduler is running. If it is not running and work is waiting, the app says so when it starts.
