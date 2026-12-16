Your photos and decisions from PyPhotoOrganizer 2.x can be brought into 3.0. The 2.x database and the archive files are only read; nothing in them changes.

1. Make a copy of your 2.x database file (PhotoDB.db) and work on the copy.
2. Choose **Migrate from PyPhotoOrganizer 2.x…** in the menu bar.
3. Give the full path of the copy, and choose **Check**. It lists what happens to each table and anything that blocks the migration. Finish any blockers in 2.x first.
4. Start it and follow its progress.
5. Read the report: the row counts table by table, and a check that sample files are found. "Everything matches" means it went well.

A new migration replaces the last one.
