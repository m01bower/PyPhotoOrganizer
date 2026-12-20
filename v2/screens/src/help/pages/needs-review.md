Some photos need a look: no date, a date that disagrees with another clue, a notes file that says something different, and so on. The app never guesses for you; it says what is wrong and suggests a fix.

## The Needs review window

Click **Needs review** in the sidebar's Review section. One decision settles a whole group of photos that share the same clue, not photo by photo.

- **On the left**, the date lists with their counts: **Quick review** (probably right; a quick look settles each group), **Needs review** (no reliable date of their own), **Problems** (two dates contradict each other), **No idea** (nothing says when they were taken), **Before 1900** and **Spot-check** (a few photos approved at import, picked at random). Below them, **Other things to look at**, such as notes files that disagree with their photos.
- **In the middle**, the groups of the chosen list. The open group has every photo ticked; untick a photo to keep it for its own decision.
- **On the right**, the question and its answers, with the suggestion already picked: the date is right, move the times by the clock correction found, the date most of the group would get, or another date you type (1988, 1988-07 or 1988-07-14). **There is no date** is an answer too, and **Another date** also offers **Date unknown**. The button says exactly what it will do.

Every decision is one **Undo** step. **Leave for later** (`L`) moves a group to the end of the list.

Keys: `↑` and `↓` or `N` change group, `Enter` accepts, `Space` shows the photos large, `Esc` closes.

## In Photos

- The sidebar's **Needs review** section lists the photos by kind of problem; `N` goes to the next photo with an issue.
- When the chosen photo has an issue, the **Issues** box comes first in the details panel. It says what is wrong; the worst issue colours the box red, orange or yellow. A good suggestion is already picked, and the button says what it will do. After a fix, **Undo** at the top right (or `Ctrl+Z`) takes it back. With several photos selected, it can use all the suggested dates at once.
- Under **Dates** in the details panel, **Accept date** takes the suggested date, and **Correct date** lets you type your own, then **Use this date**. `D` goes straight to the date choice.

Photos still waiting for approval have their own **Correct date** (`D`). See [Waiting for approval](#import-waiting).

## 1 January dates from 1999 to 2012

A camera whose clock was never set says 1 January (often 1999 or 2000) just after midnight, and older photo programs used 1 January 1999 to mean "date unknown". So a photo dated 1 January of any year from 1999 to 2012, between midnight and 1 a.m., is checked:

- **Nothing else from the camera** (no camera make or model, no program name, no exposure, lens or GPS details; orientation, resolution and colour space don't count): the date is treated as unknown. The photo is undated, like a photo with no date at all, and waits in **Needs review**. Under **Dates** the 1 January date is still listed, with "1 January 1999 with nothing else from the camera: treated as an unknown date", but it is never used as the taken date.
- **Other camera details too**: the 1 January date is kept as the taken date.

Another real date always wins over a 1 January date: a date in the file name, a notes file, a copy beside the photo or the folder's name. Any other day, such as 2 January 1999, and any year from 2013 on, is an ordinary date.

Such a photo shows the issue **Date/time never set**, with one line under it, such as "The camera wrote 1 January 2005, 00:01 — a stand-in, not the real date."

**1 January 1900** just after midnight is a stand-in too, from any program, unless you set it yourself in this app.

## Dates you set stay set

A date you give, correct or accept is written into the photo's file with a small private note from this app. If the photo is imported again later, the date is settled at once and never asked about again, even 1 January. If another program has changed the file's dates since, the note is not used and the date is checked as usual.

## Date unknown

When nobody knows when a photo was taken, choose **Date unknown** in the date choice (`D`, or **Another date** in any Needs review list, for all ticked photos at once), then **About when?**:

- **Before 1900**: the photo sits with "Before 1900 · date unknown", first of all when grouped by year.
- **Old photo (before 1950)**: the photo sits with "Old photos · date unknown (before 1950)", next.
- **No idea at all**: the photo sits with "Date unknown", last.

The photo is settled: it is never counted as a date to check. In the file the two old choices keep the year 1900; **No idea at all** leaves the file's dates alone. Photos you dated 1900 yourself before this choice existed are now **Old photo (before 1950)**; **Undo** takes a change back.

## Doubts about a date

- When the small notes file beside a photo (.xmp) gives another date, the photo is never in **Quick review**; when they are years apart it is in **Problems**.
- When dates inside the file disagree, the more they differ the lower the score; decades apart is a **Problem**. A recent date from a scanner or program beside older dates is taken as the day the photo was copied, not taken.
- A file's own created or modified date later than the others is normal and never counts as a disagreement.
- Dates in a file name are read as local time, the time on the camera's clock.
