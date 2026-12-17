Your photos and decisions from PyPhotoOrganizer 2.x can be brought into 3.0. The 2.x database and the archive files are only read; nothing in them changes.

1. Make a copy of your 2.x database file (PhotoDB.db) and work on the copy.
2. Click the **Import** tab at the top, then **Move over from PyPhotoOrganizer 2.x…** on its left.
3. Give the full path of the copy, and choose **Check**. It lists what happens to each table and anything that blocks the migration. Finish any blockers in 2.x first.
4. Start it and follow its progress. After the copy it reads every archive file where it is ("Reading the archive's files"), the way an import does: camera, size and the dates found, scored by 3.0's rules. Photos whose date needs a look go to Needs review, as after an import, and so do photos filed under a date that 3.0 reads differently (nothing is moved until you decide); a date you corrected in 2.x is kept.
5. Read the report: the row counts table by table, a check that sample files are found, and what reading the archive's files gave. "Everything matches" means it went well.

A new migration replaces the last one.
