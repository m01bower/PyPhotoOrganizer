## The archive

Your photos are on the disks listed in **Settings › Archive and disks**, in year, month and day folders. Companion files are never copied there: what the app needs of them is kept in its database.

## The database

The database is the app's record of every photo, date, place, album, mark and decision. The desktop app keeps it in its own folder, as `PyPhotoOrganizer.pyphoto.db`:

- Linux: `~/.config/PyPhotoOrganizer`
- Windows: `%APPDATA%\PyPhotoOrganizer`
- Mac: `~/Library/Application Support/PyPhotoOrganizer`

Backups go to the backup folder chosen under **Settings › Backup**. See [Backups and Utilities](#utilities).

## Choosing a folder

Whenever you choose a folder (for your photos, the database, a backup, an export, an import or a watched folder), the app shows **Is this the right folder?** with the full path in large letters before anything is made or saved: **Yes, use this folder**, **Up one level** (the folder above, in case the folder picker chose a folder you only had highlighted), **Choose again** or **Cancel**. Hidden and system folders, such as `$Windows.~WS`, `$Recycle.Bin`, `.Trash-1000`, `Windows` or `Program Files`, are never used: the app says why and offers the folder above.

Thumbnails are kept in the `thumbnails` folder in the same place; they can always be made again.

## Logs

The desktop app writes what it does, and any problem, to `main.log` (the last three files of about 5 MB each are kept). To find it, click **?** at the top right for Help, then **Show log folder**. It is:

- Linux and Windows: the `logs` folder inside the app's folder above
- Mac: `~/Library/Logs/PyPhotoOrganizer`

In a browser there is no log folder: the engine's messages go to the window it was started from.
