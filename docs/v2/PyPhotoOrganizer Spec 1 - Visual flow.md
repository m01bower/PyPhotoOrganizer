# 1 · Visual flow

Every photo is read and its date scored at import. By default it goes straight into the archive with any doubtful date, conflict or likely duplicate flagged for fixing later; an optional Review before archive switch holds every photo of that import in an import staging area inside the archive, laid out like the archive's date folders, until approved; imported folder trees become albums, not folders on disk; album suggestions, export and check-in run later as tools on archived photos.

**An upgrade, not a replacement.** Version 2 keeps today's app and copies its schema almost exactly into a new version 2 database. A one-time migration tool moves an existing database across; it only reads the old database, which stays untouched as the way back. Every difference from today's schema is listed with its reason, and after migration every feature except Review before archive is switched on, while behaviour settings, such as imports going straight into the archive, start as today.

## Why we are doing this

Today's app reads a date only from inside the file and, when there is none, files the photo under the OS date, which is just when the file was last copied. In the four-library trial, 6,834 of 42,678 files (16%) had no date inside the file; the new plan dates 5,522 of them (81%) from the folder, the filename, sidecars and other photos in the same folder.

| Library   | Files  | No date in the file | Dated by the new plan | Nothing anywhere |
|-----------|--------|---------------------|-----------------------|------------------|
| My Homes  | 2,116  | 382                 | 371                   | 11               |
| Old Bower | 1,632  | 333                 | 333                   | 0                |
| Importing | 12,406 | 1,844               | 1,844                 | 0                |
| Fjällskog | 26,524 | 4,275               | 2,974                 | 1,301            |
| All       | 42,678 | 6,834               | 5,522                 | 1,312            |

Those 5,522 dates came from the folder name or a keyword (3,771), other dated photos in the same folder (886), a sidecar (542) and the filename (323). Most (4,925) go to Needs review, because a folder or neighbour date is a suggestion for the operator, not proof. The sidecar dates survive only because sidecars are absorbed into the database; today's app never copies sidecars into the archive. The 1,312 with nothing anywhere are mostly Fjällskog scanned slides.

The plan also catches dates that are inside the file but wrong, which today's app accepts without a warning.

### Examples from the trial

| Photo                                                                   | Evidence found                                                                        | Today's app                          | New plan                                                      |
|-------------------------------------------------------------------------|---------------------------------------------------------------------------------------|--------------------------------------|---------------------------------------------------------------|
| Old Bower: Disk 4 - 1961-1965/1963-08-02-21.jpg                         | No date in the file; Mylio sidecar and filename say 2 Aug 1963; folder says 1961–1965 | OS date: the day the scan was copied | 2 Aug 1963, Needs review (sidecar, filename and folder agree) |
| Fjällskog: Digitalkamera 05/Maj 05 Tora 4 år/P1010070.JPG               | No date in the file; Swedish folder name says May 2005                                | OS date                              | May 2005, Needs review                                        |
| Importing: 2018/(10) October/2018-10-13-126.jpg                         | No date in the file; folder says October 2018 and 158 dated photos in it agree        | OS date                              | October 2018, Needs review                                    |
| Fjällskog: Snapchat/Snapchat-20140919100357.jpg                         | No date in the file; filename says 19 Sep 2014                                        | OS date                              | 19 Sep 2014, Needs review                                     |
| Fjällskog: Bilder 09/Abu Dhabi/December 09/Blandat s09 pmi 301[1].jpg | Camera EXIF says 7 Jul 2009; folder says December 2009 and 94% of its photos agree    | 7 Jul 2009, accepted silently        | Problems: the camera date is an outlier in its folder         |
| Old Bower: 1971-1973/1973-09-01-37-1.jpg                                | IPTC says 10 Jan 1973; a typed EXIF date says September 1973                          | 10 Jan 1973                          | Problems: two typed dates disagree                            |

## The new flow

<img src="media/spec-1/image1.png" style="width:4.84218in;height:8.2in" alt="Import flow · 10 steps and 3 tools, with the schema each adds" />

Import flow · 10 steps and 3 tools, with the schema each adds

Gray boxes stay as they are, amber boxes change and red boxes are new. Purple bubbles list the schema each step adds: only new tables, new columns or new allowed values, never a change to what an existing field means.

What changes in each step and why: 2 · Changes by step. Rules, scoring and schema detail: 3 · Spec and rules.
