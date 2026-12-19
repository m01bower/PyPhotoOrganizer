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

## The utilities

- **Import:** Import (on a schedule), Watched folders, Import logs.
- **Archive maintenance:** Check the archive (reads every file and compares it with its fingerprint, to catch disk errors), Find similar photos, Rename archive files, Apply rotations, Rebuild thumbnails, Purge audit history, Refresh filter albums.
- **Dates and places:** Write changes to files (dates, tags, ratings, places and edits waiting in the database), Location suggestions.
- **Export and backup:** Back up the database, Refresh all exports.

## Schedules

**Schedules** at the foot of the list shows every schedule in one place, and whether the scheduler is running. If it is not running and work is waiting, the app says so when it starts.
