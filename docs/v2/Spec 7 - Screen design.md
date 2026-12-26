# PyPhotoOrganizer Spec 7 - Screen design

15 December 2026 · design review with Claude Code, approved by the operator on 15 December 2026 · updated 24 December 2026 with the decisions since (see Changes since 15 December)

## About this document

This document records the version 2 screens as they were designed and approved on the design canvas. It sits beside the other specs:

- **Spec 3** holds the rules: what the app does and why.
- **Spec 6** was the brief handed to the designer.
- **Spec 7** (this document) shows what each screen looks like and how it behaves, including keys, wording and the choices made during design.

Where Spec 6 and Spec 7 differ, Spec 7 wins, because it is the later and reviewed version. Where Spec 7 and Spec 3 differ on a rule, Spec 3 has been updated to match, and this document says so.

**The canvas.** Every screen is a working mock-up on the Claude Design canvas: https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P. Open any board in Play mode to click through it. The menu bar on every Photo Review board links to the other screens, so the whole product can be walked from Photo Review. Each board starts fresh when it opens, so a choice made on one board is not carried to the next.

**What the mock-ups are not.** Photos, names, places and counts are invented samples. Buttons that would change files only show what would happen. The maps are still pictures made from public map data; the real app uses live offline maps (see Map and location review).

**Superseded pages.** The canvas also keeps the earlier explorations so the reasoning can be traced: Whole window (A, B, C), Filter bar (1–4), Filter window (5–10) and Building a filter (11, 12). They are not part of the design. The chosen result is on the page "Filter: chosen design" and in the Photo Review boards.

## Rules for every screen

### Layout

- **What you have chosen goes on the right.** The choices are on the left or in the middle; the panel showing what is selected, filtered, kept or about to happen is on the right. Examples: Your filter in the filter window, the details panel in Photo Review, Ready to import in the Import window, the matching photos in the album editor, the photo panel on the map. A list on the left that only picks which item to open (Saved filters, Utilities, Location review) is not a selection and stays on the left.
- **Boxed, folding sections.** The sidebar, the details panel and the filter window use the same style: each section is a box with a shaded heading; clicking the heading folds or unfolds it. A folded section can show a one-line summary in its heading.
- **Dark by default.** Dark grey surfaces with one blue accent. Amber means "needs a look", red means "will be deleted" or "is not", green means "done" or "safe".
- **Theme: Match the system (the default), Dark or Light.** Dark is the app's own look and the one the design is drawn in. Match the system follows the computer's light or dark setting and switches when it does. Light is a full, tuned theme for every screen (see Light mode). The choice is in Settings › Appearance.
- **One look everywhere.** Photo Review, the large view, the Import window, the Utilities window and every dialog use the same type, spacing, controls and keys.

### Behaviour

- **Nothing changes files until you confirm.** A change is shown with its effect first, such as "5 photos join (4 to 9)" or "2 new, 1 changed". Changes to several photos wait for Apply; album changes wait for Write.
- **Undo everywhere.** Every action that changes photos, albums or files offers Undo, and Ctrl+Z works.
- **Counts before choosing.** Where a choice changes which photos are included, each option shows its photo count before it is picked.
- **Space or double-click opens the large view** from every list of photos, wherever the photo is shown: the grid, Needs review, compare, import approval, albums. Space or Esc goes back to where you were.
- **× at the top right of every window** closes it and returns to Photo Review.
- **Plain words.** Buttons say exactly what they will do, such as "Use 15 June 2019, 10:08" or "Import 272 photos".

### Menu bar

Photo Review has a menu bar. Every screen in this document can be reached from it.

| Menu | Items |
|---|---|
| File | Import… (Ctrl+I), Waiting for approval, Import history, Utilities…, Delete vault, Settings… (Ctrl+,) |
| Filter | Filter window… (Ctrl+F), Saved filters…, Save as album… |
| View | Photo grid, Group by place then day, Large photo (Space), Map (M), Light mode, Tablet layout, Phone layout (the last three only on the design canvas) |
| Actions | Edit (E), Compare side by side (C), Underwater fix (U), Add to album… (A), Needs review, Duplicates, Duplicate rules…, Location review, Delete marked photos… (Ctrl+Del) |
| Albums | Album editor…, New album…, Export to a photo frame… |
| Help | Help (F1), Keyboard shortcuts (?), Copy or Move: your originals |

Keys settled on 15 December 2026: F always means Favourite and the filter window opens with Ctrl+F. D always means "throw away": Red X in the grid, Reject in import approval, Trash in compare.

### Keys

| Key | What it does |
|---|---|
| Arrow keys | Move between photos in the grid |
| Left and right arrows | Next or previous photo in the large view (Up and Down do nothing there; 4.0 uses them for stacks) |
| Click, Ctrl+click, Shift+click | Select one, add one, select a range |
| Esc | Clear the selection, or go back from the large view |
| Space, double-click | Open or close the large view |
| Hold Space, or press and hold | A Live Photo moves while you hold it |
| 1–5, 0 | Set stars, clear stars |
| F | Favourite on or off |
| X | Red X on or off (delete later) |
| D | Dates: the date choice for one photo; Correct date… for several |
| Enter | Title: the cursor goes to the Title in the right panel |
| T | Tags (Tag…) |
| A | Add to album |
| I | All file information |
| C | Compare side by side |
| E, U | Edit view; Underwater fix |
| R | Turn a quarter to the right |
| N | Next photo with an issue |
| M | Map |
| Ctrl+H, Ctrl+L, Ctrl+I, Ctrl+U | Photos (home), Albums, Import, Utilities |
| Ctrl+P | Print |
| Ctrl+F, Ctrl+K | Filter window; search |
| Ctrl+A | Select every photo of the list shown |
| Ctrl+B, Ctrl+E | Show or hide the sidebar; the tool bar |
| Ctrl+, | Settings |
| F1, ? | Help for the window you are in; ? shows every key |
| Ctrl + and Ctrl − | Thumbnail size in the grid (three sizes); zoom in the large view |
| Ctrl 0 | Medium thumbnails; fit to screen in the large view |
| Ctrl+Z | Undo the newest change (again for the one before). On the Import, Utilities and Albums tabs it first asks, in the app, “Undo the last change?” naming the change (Undo / Keep it; Esc keeps it) (CC-098) |
| Ctrl+Del, Delete | Trash: delete the marked photos (Delete asks first) |
| Ctrl+Enter | Start the import |
| Ctrl+M | In a box with a microphone (search, Title, Caption, Tags): voice typing; speak, then pause or press again; Esc throws it away (CC-092) |
| A, X, D | In Waiting for approval: approve, reject, correct date |
| K, X, O, Ctrl+Enter | In compare: keep, Trash, keep only this one, apply |
| Enter, L | In Needs review: accept the suggested fix; leave this group for later |

This table is the key map of 19 December 2026 (CC-071, CC-073). The app's own list (Settings › Keys, the ? window and Help) is the full one. Ctrl+S "write album changes" is **Open**: it was designed but is not in the app (see Open items).

## Photo Review

The main window. Sidebar on the left, filter bar and grid in the middle, details on the right.

![Photo Review, one photo selected](screens/PhotoReview.jpg)

### Sidebar

Boxed, folding sections in this order: Pinned, Library, Needs review, Archive folders, Original folders, Albums, Saved filters, Tags, Ratings and colours, Map, Trash and duplicates. Each node shows its photo count. The sections used most start open and the rest start folded, so everything fits without scrolling. The boxes replace the earlier Library, Albums and Review tabs.

### Filter bar

The bar above the grid holds **shortcuts**: one-click filters chosen by the operator.

- **The default five:** Date, Marks, Favourite, Original folder, Issues, in that order.
- **Marks** opens one small panel with Rating, Colour label, Favourite and Red X.
- **Issues** is the date-quality issue list (no date, dates disagree, likely duplicate and so on). The name "Issues" is used everywhere, on the bar and in the window.
- Clicking a shortcut sets that filter right there, in a small drop-down. Each filter in use shows its value on the bar, with × to remove it.
- **Filter** opens the full filter window.
- **Choosing what is on the bar:** every line and every section heading in the filter window has a pin at its right end, with "Show on bar" when pointed at. A pinned section becomes one shortcut that opens that whole section; a pinned line becomes a shortcut for that filter. The **+** after the last shortcut opens a checklist of every section and filter, so the bar can be changed without opening the window. Shortcuts can be dragged into any order; a blue line shows where one will land. **Back to the default five** appears in the checklist once anything has changed. If the shortcuts do not fit on one line, the bar wraps to a second line.
- Pinning changes only what is on the bar, never which photos are shown.

![The filter bar with the default five](screens/FilterFinal.jpg)

![The Marks shortcut open](screens/FilterFinalMarks.jpg)

![Choosing what is on the bar](screens/FilterFinalAdd.jpg)

### Filter window

![The filter window](screens/FilterFinalWindow.jpg)

- **Left:** every filter, in boxed sections: When, Where, What, Marks, Date quality. Common choices sit on each line; clicking a line opens its controls under it.
- **Right:** **Your filter**, the filter built so far, with a plain-English sentence at the bottom, such as "Taken in June 2019, not tagged Family, and (4 stars or more, or Favourite)".
- **Dates:** Between, On, After or Before, then the start and end. **Or another date range** adds another range.
- **Is / is not:** a switch at the top of every filter. Anything set to "is not" shows in red, so what is being left out is easy to see.
- **And / or:** the word between two rules can be clicked to switch between "and" and "or".
- **Groups:** **Add a group** makes a bracketed set of rules, for mixed logic such as *June 2019 and not Family, and (4 stars or more, or Favourite)*. There is no limit on groups.
- The photo count updates as choices change. **Show photos** closes the window and applies the filter. **Save** saves it as a saved filter.

Change to Spec 3: filters used to combine only with "and". They now combine with "and" by default, and the operator can choose "or" and make groups. Spec 3 (How filters combine) and Spec 2 are updated to match, and a saved filter is stored as a tree of rules and groups.

### Grid

![Several photos selected](screens/PhotoReviewMany.jpg)

- **Sizes:** small, medium (the default) and large, by the three size buttons, Ctrl + and Ctrl −, or right-click in the grid.
- **Marks on photos:** a rating shows as one star and a number (★4); favourite, colour label, edited, stack and review level are small corner badges. A photo with a problem other than its date shows an orange warning sign. A damaged file (cut off, or details that could not be read) also has a small red file mark, in the grid and in the large view's strip, which stays after Keep; its Details show a "Damaged file" line with the import's words (CC-103). Marks can be hidden from the View menu.
- **Live Photos and videos (CC-075):** a Live Photo (an iPhone still and its few seconds of movement) is one photo with a small **LIVE** badge top left; its movie is never a video of its own in a grid, a count, Duplicates or Needs a date. Pressing and holding the mouse on it (about 0.3 s), or holding Space on it, plays the movement in place, at 720 pixels, until let go; a quick Space still opens the large view. A video shows **▶ 0:42** (its length) top left. A Live Photo's movie whose photo was never imported stays a short video, noted "Live Photo motion, photo not found". Whatever is done to a Live Photo (delete and restore, albums and album folders, tags, title, owner) is done to its movie in the same step and Undo.
- **The red X crosses the whole photo,** everywhere it is shown. It fades when pointed at, so the picture can still be checked.
- **Groups:** a shaded heading per group. Click it to fold the group; tick its box to select the whole group.
- **Group by** (View menu), in the same sections as the filters: When (day, month, year, holiday), Where (location, original folder, camera, import session), What (album, tag), Marks (rating, colour label), Date quality (date level, issues, duplicate group, camera batch, time cluster). **Then by** adds a second level shown as smaller headings, such as Location, then Day. Two levels at most. Order: oldest or newest first.
- **Right-click on a photo:** stars, colour labels, Favourite, Red X, Correct date, Add to album, Tag, Rotate, Delete, Open large. With several photos selected it acts on all of them.

![Grouped by location, then day](screens/PhotoReviewGroups.jpg)

### Details panel

Boxed, folding sections that follow the selected photo. **Changed on 19 December 2026 (CC-073)** so the panel fits without scrolling, in this order:

| Section | What it holds | Starts |
|---|---|---|
| Preview | The photo (Red X drawn on it), with zoom and a button to open it in its own window | Always shown |
| Marks bar | Stars, colour labels, Favourite (heart) and Red X, right under the photo (replaces the Marks section) | Always shown |
| Title and Caption | Edited in place; Enter keeps, Esc puts back | Always shown |
| Date | The date, its score, where it came from, Accept date, Correct date | Open only while the date needs checking; folded once settled, with the date and a tick in its heading |
| Issues | Shown only when the photo has an open issue | Open |
| Location, Tags, Albums, Copies | A short summary in the heading | Folded |
| Information (was "File and camera") | File, size, camera, lens, where it came from, the Open original / archive copy links | Folded |
| All file information… | A link at the very bottom (I) | Always shown |

**Several photos selected:** the same order for all of them: the marks bar (at once, with Undo), one **Title** and **Caption** for all ("3 of 10 already have a title"; when some have a different one, "Replace titles?" asks: Cancel, Only the N without a title, or Replace on all), **Date** (One date for all N…, D), Issues, **Tags** (+ Tag for all N) and All file information…. There is no selection bar; the right-click menu has every action.

**Quick edits removed (CC-081, 19 December 2026):** the Quick edits section is no longer in the details panel. Its edits are in the right-click menu, the keys (E, R, U) and the tool bar under the photos.

### Tool bar under the photos

**Added 19 December 2026 (CC-081).** An optional bar under the Photos grid and under an album's photos that looks like the old Quick edits: big icon buttons with their names under them, acting on the selected photo(s) with the same handlers as the right-click menu and keys: Quick Fix, Red-eye, Straighten, Rotate (R), Edit (E), Underwater fix (U), Title (Enter), Tags (T), Dates (D), Add to album (A), Delete mark (X). The number of chosen photos shows at its left. Buttons are never greyed out: with nothing chosen (or several where one photo is needed: Red-eye, Straighten, Edit) a click says so in plain words.

- One row, about 36 px high, at any width (the operator asked for half its first height), words at 13 px. The tools the middle pane has no room for are behind **More** at the right end, the least used ones first; it follows the side panels as they are dragged.
- On by default, for new and existing users. Kept on this device (Settings › Appearance › Photo grid: "Show the tool bar under the photos").
- Its × hides it and says "Tool bar hidden. Turn it back on in Settings, or press Ctrl+E." with Undo.
- View (above the grid): "Tool bar: Show tools / Hidden". Ctrl+E shows and hides it (Ctrl+B is the sidebar's); Settings › Keys can change it.
- Not in the large view, which keeps its own buttons. Ctrl+E in the large view or in Compare side by side says "The tool bar is on the photo grid. Go back to the photos to use it." (CC-102)

### Issues box

When a photo has a problem, an Issues box comes first in the details panel and says what is wrong in plain words.

![A photo with two issues](screens/PhotoReviewIssue.jpg)

| Issue | What the box asks |
|---|---|
| Dates disagree | Which date is right? Each date with its source; a bad one is flagged, such as "Date/time never set" |
| No date of its own | Is one of these clues right? Or another date (day, month or year), or No date |
| Date needs a quick look | Is this right? |
| Photo and its notes file disagree | Each detail that differs, with what the photo says and what the notes file beside it says; Keep the photo's or Keep the notes file's, per detail or for all, with Undo (CC-074). "Notes file" is explained once: the .xmp file beside the photo, made by programs such as Mylio |
| Places disagree | Which place is right? |
| Before 1900 | Is this year right? |
| Nothing says when it was taken | Enter a day, a month or a year, or No date, or Date unknown |
| Date/time never set | The stand-in date in words under it, such as "The camera wrote 1 January 2005, 00:01 — a stand-in, not the real date." (CC-081) |
| Looks like a duplicate | Keep the larger, or keep both? |
| Several almost the same | See all of them (A, B, C), keep all, keep only one, or compare side by side |
| This file is damaged | What is wrong, in the import's own words ("This video is damaged or cut off: part of it is missing. It was copied as it is."); **Keep it as it is** (stop asking, with Undo) or **Move to Trash…** (CC-103) |

- The worst issue comes first; the box is red, orange or yellow by seriousness, with any other issues listed below.
- When the app has a good suggestion it is already picked, and the button says exactly what it will do.
- After a fix: a green confirmation with Undo, then a button to the next photo with an issue (N). Enter accepts.
- "Keep only this one" says how many other photos go to Trash.
- With several photos selected, the box counts each kind of issue and can apply all the suggested dates at once.
- **Date unknown (CC-082, 19 December 2026).** The date choice has a **Date unknown** button next to Day, Month and Year. It is offered wherever a photo in the library is given a date: the Issues box, Correct date, the details panel and every Needs review list, for all ticked photos at once. It asks "About when?": **Before 1900**, **Old photo (before 1950)** or **No idea at all**. The photo is settled at once and never asked about again; the Date section says, for example, "Date unknown — old photo (before 1950), decided". Grouped by year, oldest first: "Before 1900 · date unknown", then "Old photos · date unknown (before 1950)", then the real years, then "Date unknown" last (newest first turns this round). Sort by date puts them in the same places, after any real date before 1900. The sidebar's Before 1900 line counts the Before 1900 ones. In the file the two eras keep the year 1900 and No idea at all keeps no date, each with the app's private marker, so a new import brings the decision back. A 1900 date given by hand earlier becomes Old photo (before 1950).
- **Doubts lower the date's score (CC-081).** A notes file that disagrees with the photo about the date never leaves it in Quick review (years apart: Problems). Dates inside the file that disagree lower the score, more for more and stronger disagreement (decades apart: Problems); a modern scan or program date beside older typed dates is the copy date, not the taken date. Title, caption and tag differences stay in the notes-file issue only. A file date (created or modified) later than the others is never a disagreement.
- Photos dated only to a month or year get their own heading, such as "July 1988, day not known". A photo dated only "June 2019" does not match a "14 to 21 June 2019" filter, because its day is not known.

![Old scans, with month, year or no date](screens/PhotoReviewScans.jpg)

## Large photo view

![Large photo view](screens/LargePhoto.jpg)

| To do this | Use |
|---|---|
| Open | Space, double-click, or right-click and Open large |
| Go back | Esc or Space |
| Next or previous | Left and right arrows, the side arrows, or the strip of small photos at the bottom |
| Zoom | Ctrl + and Ctrl −; Ctrl 0 fits the screen; double-click jumps to 100%; drag to move |
| Mark | 1–5, F, X |
| Title | Enter (opens the details with the cursor in the Title) |
| Dates | D |
| All file information | I |
| Print | Ctrl+P |

- The thin bar at the top holds Back to photos, the photo's name, zoom and Details. The photo strip is at the bottom.
- The marks are on the photo itself, in the same corners as in the grid, and can be clicked there. Unset marks appear when pointing at the photo.
- An issue shows as a coloured button at the top; clicking it opens the same Issues box.
- A Live Photo has a **LIVE** button in the top bar: it plays the movement over the photo at full size, once.
- A video plays with its own controls. One the app's Chromium cannot play as it is (HEVC from newer iPhones, AVI, WMV) plays from a copy the engine converts while it plays (H.264, kept in the engine's memory only, never on disk; the original is never changed), using the computer's own ffmpeg (never bundled). In a browser such as Safari the original plays when the browser says it can. Without a usable ffmpeg it says "This video can't be played inside the app" with **Open in my video player**, and a **Play it inside the app** note: ffmpeg is a free video tool, how to get it on this computer (Linux, Windows or Mac words), and **Check again** (found without a restart). Settings › General has a Videos section: "Video converter: found" or "not found", with the same note.
- With several photos selected, the view steps only through those photos; marks apply to the photo shown, and the selection is still there on return.
- **Never a white stage (CC-102):** opened from Compare side by side, Look-alikes or a stack, the view fetches any photo the grid has not loaded (its picture and the strip around it), showing a light "Loading…" meanwhile; a photo that cannot be found says "This photo could not be found. It may have been deleted."

![Large view, details open, with issues](screens/LargePhotoIssue.jpg)

## Export: Live Photos

When the chosen photos include Live Photos, the Export window asks **Photo only** (the standard) or **Photo and motion**: the photo and its movie go out under the same name (IMG_1234.HEIC and IMG_1234.MOV), so a phone or Apple Photos shows it moving again.

## Print

Added on 19 December 2026 (CC-073). Print is for a photo or a few to put on the fridge or send to a relative who has no computer, so it stays simple and uses the computer's own print window for the printer, paper size and copies.

**Now (built):**

- **Print…** is on the right-click menu and on `Ctrl+P` in every grid (Photos, an album, the map's strip) and in the large view.
- A Print window shows the pages to come: one photo on each page, filling it, turned to fit (a wide photo on a landscape page, a tall one on a portrait page), with a page number under each.
- **Title under each photo** (a big tick box, kept for next time) prints the photo's title under it; photos with no title print without a line.
- **Print…** opens the computer's print window. The full-size picture prints; when its disk is not connected, the large preview prints instead. At most 200 photos at a time.

**Later (designed, not built):**

| Choice | What it does |
|---|---|
| Photos on a page | 1 (now), 2, 4 or 6, in a grid with even margins; each photo turned to suit its cell |
| Contact sheet | Many small photos (for example 5 × 6) with the file name or title under each, for picking which to print large |
| Under each photo | Nothing, the title, the title and date, or the caption |
| Paper and margins | Normal or no margins (borderless where the printer can); A4 or Letter comes from the print window |
| Send instead of print | Save as PDF to e-mail (the computer's print window already offers this on most systems) |

## Compare copies and similar photos

![Three photos almost the same](screens/PhotoReviewSimilar.jpg)

![Side by side](screens/ComparePhotos.jpg)

- Every copy or similar photo is shown side by side, one column each. **Zoom is locked:** zooming or dragging one moves them all.
- Details sit under each photo; differences are highlighted and blanks say "Blank".
- Keys: K keeps, D sends to Trash, O keeps only that one, Enter finishes.
- **Before anything changes** the "You are keeping" panel on the right shows what will happen to the kept photo:
  - missing details are listed with where they will come from;
  - a detail that differs between copies must be chosen, and the finish button stays locked ("Choose 1 detail above to finish") until it is;
  - a kept photo that is smaller or less sharp gets a warning and the better one is offered;
  - **Came from** lists every folder; the kept photo keeps its own and the others are added as "Also found in";
  - **N other details checked** summarises every other field, with Show all.
- Stars and captions that differ are set to **Ask me** in the duplicate rules (the standard). Tags and albums from all copies are added together. Photos taken seconds apart keep their own date and time.
- Nothing changes until Finish, and one Undo reverses it. The field-by-field merge rules are in Spec 3 (Metadata merge).
- **Stack these (CC-102):** Compare side by side on a selection has a **Stack these** button (the photos into one similar stack). Opened from ticks in Look-alikes, leaving without stacking or applying asks at the foot of the window "Stack these N photos?" with **Stack** (Enter) and **Leave them apart** (Esc). The right-click menu of any grid has **Stack these** when two or more photos are chosen. Photos in two different open stacks are refused, in the engine's plain words.
- **Similar photos has the filter bar (CC-102):** the same bar as the grid, above the stacks and Look-alikes; the stacks shown are those with at least one photo the filter finds, and Look-alikes lists only the photos it finds.

![One kept, blanks filled in](screens/CompareKeep.jpg)

![Two copies that disagree](screens/CompareCopies.jpg)

## Needs review

One decision settles a whole group, not photo by photo. Photos are grouped by a shared clue, such as a folder or a camera with the wrong clock.

![One decision for a whole folder](screens/ReviewFolders.jpg)

- **A folder of scans:** "Is 1987 right?" for every photo in it at once.
- **Camera clock wrong:** moves every photo by the same amount, with the old date crossed out and the new one below.
- **No date anywhere:** type a day, a month or a year, or say there is no date.
- Untick a photo and it stays in the list for its own decision.
- Keys: up and down change group, Enter accepts, L leaves it for later.
- Sidebar lists: the date levels, before 1900, Problems, Places disagree, Notes files disagree, Duplicates, Similar photos, iPhone edits, Small pictures (CC-101), **Damaged files** (photos and videos copied as they are with part of the file damaged, each with Keep it as it is or Move to Trash, CC-103) and location review. A Spot-check list in the sidebar is **Open**: it was designed but is not in the app (see Open items).
- **Small picture (CC-101):** the Issues box says "This is a small picture", why ("It was imported because it may be a real photo. Pictures this small are often thumbnails or copies sent by a messaging app."), the question with the picture's size, and two buttons: **Keep it** (the question goes; it cannot be undone there, a Red X deletes it later) and **Delete it** (Red X and the delete vault, with Undo).

![Camera clock wrong](screens/ReviewProblems.jpg)

![No date anywhere](screens/ReviewNoIdea.jpg)

### Settling duplicates together

![Settle the duplicates together](screens/ReviewDuplicates.jpg)

- **Nothing to choose:** one button settles every group where nothing differs. Each group shows the copy kept, the copies going to Trash and what is filled in. Any group can be unticked first, and one Undo brings everything back.
- **Need you:** groups where something really differs (stars, date) open one at a time in compare.
- Similar photos are never settled in bulk; only the operator picks the best shot.
- **Similar photos window, details (CC-100):** under each photo in Stacks and Look-alikes: the date and time, or the date and "no time"; the camera (make and model, or "Camera not known"); the place, when approved; how alike in words and number ("Nearly identical · 2 of 64"). Look-alikes adds "Why not stacked?" in plain words, a Tick box on each photo, and two buttons: **Compare side by side** (the compare view on the ticked photos and the one searched from) and **Stack these** (one stack, written down as the person's correction). Pressed with nothing ticked, they say "Tick one or more photos first." on screen; no browser dialogs.
- Nothing is settled at import or by itself; the operator presses the button.

### Duplicate rules

The **Rules** button on the Duplicates and Similar photos lists opens the rules. Counts change as a rule changes.

![Duplicate rules](screens/DuplicateRules.jpg)

| Rule | Standard | Can be changed |
|---|---|---|
| Same file, or exactly the same picture | Always a duplicate | No |
| What else counts as the same picture | Normal: smaller copies and copies re-saved at lower quality | Exact, Normal or Loose |
| Which copy is kept | Largest | No |
| If sizes are equal | Best file quality, then camera's date, most details, preferred folder | The order |
| Stars or captions differ | Ask me | Keep highest stars, longest caption |
| Dates or places differ | Ask me | No |
| Similar photos | Taken within 2 minutes | 2 seconds, 10 seconds, 1 minute, 2 minutes, 10 minutes |

Loose also finds small crops and colour changes, but those are always decided by the operator. The thresholds for each setting are to be tuned on real libraries.

## Edit view

Press E on any photo. The original is never changed; every change is listed with its own remove button, and Revert to original undoes everything.

![Edit, everything in one panel](screens/EditView.jpg)

- One side panel: Quick Fix, turn, straighten with Auto Straighten, crop, red-eye, brightness, contrast, saturation, and Underwater fix.
- The first time a photo is straightened, a short note under Straighten says straightening is kept in the app only (the file is not changed; other programs show the photo as it was; Export and Apply rotations draw it in, the corners cut a little); **Got it** closes it and a **?** beside Straighten shows it again (CC-079).
- **Crop:** drag the corners or pick a shape (aspect presets).
- **Original and edited side by side,** or a before-and-after toggle.
- No refresh button: the picture updates as a slider moves.

![Crop](screens/EditCrop.jpg)

![Original and edited, side by side](screens/EditBeforeAfter.jpg)

### Underwater fix (core build, module C16)

![A dive selected](screens/UnderwaterStart.jpg)

![The whole dive](screens/UnderwaterDive.jpg)

![Touching up one photo](screens/UnderwaterPhoto.jpg)

![Depth map](screens/UnderwaterDepth.jpg)

- Select the photos and press U, or Underwater fix. **Whole dive** fixes and shows every photo of the dive at once, each measured on its own; click one to touch it up. **This photo** gives all the sliders for one photo.
- Controls: **Water type** (blue ocean or green lake; the wrong one looks purple), **Depth** (how much colour far things get back), **Strength**, **Warmth** and **Tint**, plus brightness, contrast and saturation.
- **Apply these touch-ups to the rest of the dive** copies those settings, not crop or turn. **Reset this photo** goes back to what the app worked out.
- Photos touched up by hand keep their own settings when the whole dive changes.
- **Check this one** marks photos where the distance is a guess, such as mostly open water.
- **Show depth map** shows the app's distance estimate.
- **One dive** is underwater photos with no gap longer than 45 minutes; this can be changed, or the photos selected by hand.
- The depth model is downloaded, with a progress bar, the first time the fix is used; the depth map of a photo is worked out once, with a progress bar.

**Prototype finding (15 December 2026).** On the operator's 18 test photos (one dive, re-saved by an app, no camera data) the best method was: remove each colour channel's black offset, rebuild red from green, white-balance partly on the brightest unclipped pixels with the gain capped at three times, then a light local contrast boost. Grey-world balance and channel matching failed (violet cast, banding). Photos whose red channel is almost flat can only be rebuilt, not recovered, so camera originals are needed for the final tuning.

## Import window

Replaces today's seven tabs with four views down the left: Start an import, Running, Waiting for approval, Import history. Settings, logs and archive maintenance move to the Utilities window.

![Start an import](screens/ImportStart.jpg)

### Start an import

- A list of sources (camera card, folder, phone), each with when it was last imported, how many new photos it has, and a **Wait for my approval** tick box. A file its last import could not import, or that the photo filter skipped, is never a new photo: the row says "1 file not imported last time" or "49 skipped last time; checked again with your current settings" instead, and the Import count leaves them out (the skipped ones are checked again with the current settings and come in if they pass). When the source's last import had problems, a red line says "Last time: 5 problems · Show them", which opens that import in Import history on its Problems list (CC-103).
- **What to skip,** in one box that folds away: folder names, the smallest file size, sub-folders, and **Skip videos** (unticked by default). A fixed line says files that are not photos or videos are always skipped and listed in Import history. RAW files are in that line until RAW support arrives.
- **Originals: Copy or Move.** Copy is the default.
  - Copy: originals stay where they are; the operator deletes them when ready.
  - Move: each original is deleted only after its copy in the archive has been read back and matches, and nothing is deleted until the whole import has finished. Anything that failed stays where it was. Locked cards and read-only folders are only copied.
  - Today's app moves first and checks afterwards, so a failed check loses the original. Version 2 never does that.
- **Speed:** Background, Normal (default) or Full, all at low priority; **Run overnight instead…** schedules it, and a scheduled import uses the whole machine.
- **Ready to import** on the right: what goes straight into the archive, what waits for approval, what is already there, and the new album. It updates as ticks change.
- One button: **Import 272 photos**, or Ctrl+Enter.

### Running

![Import running](screens/ImportRunning.jpg)

- A progress bar, the steps in plain words (including Find similar shots for sources with Wait for my approval), eight totals (added, waiting, already in the archive, copies in this import, similar shots, looks like one in the archive and so on) and the photos just copied.
- Pause, and Stop, which asks first. A note says not to delete the originals until every file has a copy (with Copy).

### Waiting for approval

Shown when Wait for my approval is on. Tabs at the top switch between imports waiting.

![Waiting for approval, by date](screens/ImportApprove.jpg)

- **By date:** photos grouped by the date folder they will go into, with their date level and the reason. A approves, D rejects, C corrects the date; a corrected photo moves to its new date at once. **Approve all Good** does them in one go but leaves out photos that have similar shots until one is picked. Ctrl+Z undoes.
- **Similar shots:** a burst shown in one row with the sharpest marked as a suggestion only, never chosen for the operator. **Keep only the sharpest**, **Keep all**, **Side by side**. Rejected photos get the red X and go to the delete vault. A re-sent smaller copy shows beside the archived photo, with **Don't import it** and **Import it as well**.
- **Copies:** files found twice in the import show which copy is kept and why, with **Keep this one instead**; files already in the archive are listed and not imported again. A copy exported from this library (known by its hidden note) is listed with its photo as **Your exported copy**; one changed in another program since shows **Edited elsewhere** and **Keep as a new version of this photo** (CC-080).

![Similar shots](screens/ImportSimilar.jpg)

![Copies](screens/ImportCopies.jpg)

### Import history

![Import history](screens/ImportHistory.jpg)

Past imports, each with a green "Safe to delete the originals" line when every file has a checked copy. Totals link to the photos. The file list can be searched and filtered (including Copies), with **Try again** on failed files and **Import anyway** on skipped ones. An exported copy that came back reads **Your exported copy**; one changed in another program since reads **Edited elsewhere**, with **Keep as a new version of this photo** (the check-in path: it becomes the photo's picture, the one before kept in its revisions), and afterwards **Kept as a new version** (CC-080). A problem's words are shown in full in the Why column (they wrap), never cut off behind a tooltip; an iPhone edited copy the import kept as its photo's edited version is said to be kept, never "not kept" (CC-103).

### Export

Right-click › **Export…**: the folder, the pictures (as you see them, or the original files), **Turn photos upright for old photo frames** (a tick box, off unless ticked and remembered: photos with no edits or turns of their own whose camera only noted which way up it was held are turned in the copy itself, for frames and TVs that ignore the note; CC-080), Enriched or Original, the sidecar types, and the check-out tick. The right side shows what will be written. Every copy carries a hidden note (the photo, this library and when it was exported) so an import recognises it when it comes back (CC-080).

## Album tree editor

Tree on the left, the album's settings in the middle, its photos on the right. Every change is a draft until **Write**.

![A filter album](screens/AlbumTree.jpg)

- **Filter album:** a saved filter and where it looks. Each "where it looks" choice shows its photo count before it is picked, and there is no default. A new filter album shows "Choose where … looks" instead of Write until it is chosen.
- **Changes waiting:** each draft change with its effect ("5 photos join (4 to 9)"), Discard and Write. A move shows its knock-on effects, such as another album going from 4 photos to 1.
- **Hand-picked album with suggestions:** a suggestions strip from its suggestion filter, plus a Find photos to add tab.
- **Grouped filter album:** generated sub-albums in italics, each with Make a separate album from this.
- **Export to a photo frame:** target, names, shape, "2 new, 1 changed since the last Refresh", Refresh and Rebuild; the tick box **Turn photos upright for old photo frames** (off unless ticked, kept per album; ticking it makes the sideways copies "changed", replaced at the next Refresh; CC-080).
- Rules enforced: a protected album cannot be deleted or moved out of; nothing hand-picked goes inside a filter album; an album cannot go inside itself.
- Keys: Ctrl+Z undoes, arrows move through the tree (Ctrl+S to write is **Open**, see Open items). Albums can be dragged, or moved with Move to.

Choices made during design (approved):

- Top-level filter albums offer only "The whole archive", because "within the parent" means nothing at the top.
- "Within the parent" means the parent's photos including its own sub-albums.
- Refresh and Rebuild act at once instead of waiting for Write, since they copy files and do not change the tree.
- An album that only holds other albums has a stack icon; the word "folder" stays for folders on disk.

![Changes waiting](screens/AlbumChanges.jpg)

![New album, filter not finished](screens/AlbumNew.jpg)

![Hand-picked album with suggestions](screens/AlbumHandPicked.jpg)

![Filter album grouped into sub-albums](screens/AlbumGrouped.jpg)

![Export to a photo frame](screens/AlbumExport.jpg)

## Saved filters and Add to album

![Saved filters](screens/FilterList.jpg)

- **Saved filters window:** a list with system filters first and locked, then the operator's own, with New, Edit, Copy, Rename, Delete and Used in.
- **System filters cannot be edited,** only copied.
- **Changing a filter** shows, before saving, what happens to every album that uses it, such as "4 join (4 to 8)".
- **A filter that albums use cannot be deleted;** the window lists those albums so they can be changed first.
- **Add to album** (from a Photo Review selection, key A): a picker of albums. Filter albums are left out, because a filter decides what they hold. Picking an album that only holds other albums offers to make a new album inside it.
- **Save as album** (from the filter bar) will not finish until where its filter looks has been chosen, as in the album editor.

![A system filter, locked](screens/FilterSystem.jpg)

![Changing a filter](screens/FilterEdit.jpg)

![Deleting a filter that albums use](screens/FilterDelete.jpg)

![Add to album](screens/AddToAlbum.jpg)

![Save as album](screens/SaveAsAlbum.jpg)

## Delete marked photos

![A last look](screens/DeleteMarked.jpg)

- Every photo with the red X in a grid for a last look, with the count and total size. Any photo can be unmarked there.
- **Delete is one click, with Undo,** because the delete vault can bring photos back. The photos move to the delete vault.
- **The delete vault:** restore selected photos (back to their date folders, with their albums and tags), or erase them. **Empty the vault** asks twice, as today. Erasing removes the files but keeps their records, marked purged, so history and import logs still make sense.

![Two unmarked before deleting](screens/DeleteKept.jpg)

![The delete vault](screens/DeleteVault.jpg)

## Utilities window

![A utility with a preview](screens/UtilRename.jpg)

- A list down the left in five groups; the selected utility on the right with its description, settings, a preview where it has one, **Run now**, **Schedule**, and its last run and result. A utility that found problems has a warning mark in the list.
- **Import:** Watched folders, Import logs.
- **Watched folders** (CC-077): at the top of the utility, the list of watched folders and **Add a watched folder…**; per folder its Album (none, an album picked, or a folder-tree album where new subfolders become folders with path tags), Originals (Copy, or Move with "Files dropped here will be moved into your library and removed from this folder after they're checked."), Owner, New photos (wait for approval or go straight in), When (on the schedule or only when run) and On/Paused. Below the list **Run now** and the last run in plain words ("12 new photos from 'Xmas/2026' added to Old Bower Pictures › Xmas › 2026"); runs are also in Import history. Import itself is one-time: a source is never looked at again by itself.
- **Choosing a folder** (CC-078): every folder choice (Setup's base and four folders, the database, backup, watched folders, import sources, exports, restore, archive disks) goes through one chooser (src/components/FolderChooser.tsx): after the desktop picker, "Is this the right folder?" shows the exact full path in large text with Yes, use this folder / Up one level / Choose again / Cancel; nothing is made or saved before Yes. Hidden and system folders ($…, .…, System Volume Information, Windows, Program Files…, /usr…) are refused with a plain reason and Up one level. The folder confirmed is the place itself; only a whole disk (a drive's top or the home folder) gets one folder made, by its own button ("Make the folder PyPhotoOrganizer-Backup here"). Never two levels.
- **Back up with no backup folder yet** (CC-077): any Back up action opens **Where should your backup go?** there, suggesting a PyPhotoOrganizer-Backup folder on another disk than the library; the library's own disk is allowed after a warning; once chosen, the backup starts. Setup ends with the same question and a **Later** button; Later keeps a reminder in the main window until a folder is chosen, and the first backup runs after the first import.
- **Owners…** (CC-102) at the foot of the list, under Schedules: opens Settings › Owners (whose photos the archive keeps) over the window.
- **Archive maintenance:** Check my library, Find similar photos, Rename archive files, Rebuild thumbnails, Purge audit history.
- **Dates and places:** Write changes to files, Location suggestions.
- **Export and backup:** Back up the database, Refresh all exports.
- **Advanced:** Apply rotations, its description starting with a red **WARNING:** label ("Makes a new copy of each photo with the turn drawn in. Most people never need this."). Run now and Schedule… first open a warning window (Continue / Cancel): a new copy, saved again, the original kept in revisions; Export is the better way to send turned or straightened photos to a frame or a website; and, when straightened photos are included, that they are redrawn level with the corners cut and that later copies may no longer be recognised (CC-079).
- **Check my library** (CC-079, was Check the archive): a large tick box per check (Files are safe; Your changes are in the files; Live Photos are paired; Nothing missing, nothing extra; Counts agree), a big **Check all** and **Check** for the ticked ones, in place of Run now. The report: "All good", or each part's line and a short list of findings, each with **Fix it** where the app can mend it and "What to do" in plain words where it cannot. A disk that is not plugged in is said once.
- **Running:** progress, what has been found so far, Pause and Stop. The window can be closed; Photo Review shows the job at the bottom while it runs.
- **Schedules:** every night, every Sunday or the first of the month at 02:00. Scheduled utilities use the whole computer and run even when Photo Review is closed.

![Last run found problems, scheduled weekly](screens/UtilCheck.jpg)

![A utility running](screens/UtilRunning.jpg)

## Map and location review

![Map, bubbles by place](screens/MapItaly.jpg)

- Opens from the sidebar Map node, the View menu or M. A real map with photos grouped into numbered bubbles that split as the map zooms in. Clicking a bubble opens its photos in the panel on the right.
- A year bar along the bottom shows where photos were taken over time and narrows the map to one year.
- **Use visible area as filter** turns the map area into the location part of the filter.
- The panel says how many photos have no position and points to Location review.
- Bubbles are blue with a white edge; the selected bubble has an amber ring.

![Zoomed in, a bubble opened](screens/MapTuscany.jpg)

**Location review:** suggestion groups on the left, the map in the centre with solid pins for known positions and hollow pins for suggestions, a phone track as a dashed line where one was used, thumbnails at the bottom with Has GPS or Estimated, and Accept, Move, Set place…, Reject and Skip. Nothing is placed without the operator, and every accepted position records how it was found.

**Places are only suggestions (CC-096).** The window says so at the top: "These places are only suggestions. Nothing is saved until you accept it, and you do not have to." Only a person's OK or the photo's own camera GPS makes a place real; positions worked out from other photos, tracks, place words or a weakly paired sidecar are suggestions only. **I don't need places for these** puts the ticked photos' suggestions away and stops new ones for them; Undo brings them back. Places the app had approved by itself in an older version come back as suggestions after the upgrade, said once.

**No place yet (CC-096):** a built-in line in the sidebar's Review section, below Location review (when Map and places is on), with its count: every photo without an approved place (a suggestion is not a place). Clicking it lists them in the grid, so the person can find them and decide whether to set places.

![Location review](screens/MapLocations.jpg)

### Map data

The mock-up shows three fixed pictures (Europe, Italy, Tuscany) made from Natural Earth and Copernicus elevation data. The real map is live: drag, smooth zoom from the whole world to street level, with every road and village. It uses MapLibre with OpenStreetMap data in Protomaps files read directly from disk, with no map server, account or fee (Spec 3, Map files).

- **Built in:** the whole world down to town level, so photos anywhere show at once, offline.
- **Detail where your photos are:** street-level maps are downloaded automatically, once, for the areas where the operator's photos were taken (a few hundred MB to a few GB per region).
- **When online:** anywhere else can load detail live. This can be switched off.
- **Map storage** in Settings lists the downloaded areas with their size, with Remove and Add an area. (Not drawn yet.)
- A full street-level map of the whole world is about 100 GB, which is why it is not installed by default.

## Settings

![Settings, Appearance](screens/SettingsAppearance.jpg)

One Settings window (File › Settings…, Ctrl+,) with its pages down the left: General, Appearance, Archive and disks, Import, Map storage, Features, Keys, Accounts, Backup, Advanced. Changes are saved as they are made; there is no OK button.

- **Appearance:** Theme (Match the system, Dark, Light) with a small picture of each; the window repaints the moment one is chosen. Match the system says what the computer is set to now. Accent colour (four, each tuned for dark and for light). **Behind photos:** always dark grey (recommended) or follow the theme. Marks on photos on or off. Text size Normal or Large.
- **Features:** one switch per optional feature: Wait for my approval, Date-based file names, Similar photos, Map and places, Underwater fix (with a note that it downloads a 100 MB depth model the first time), Write changes into files, Google Photos export (needs a Google account under Accounts). People shows "Coming later". Turning a feature off hides it everywhere and stops its background work; nothing is deleted, and turning it on brings it all back.
- **First open of the map (CC-098, CC-099):** the world map is not bundled; the first download is the whole world down to zoom 8 (about 0.57 GB). The first time the map is opened in a run of the app without it, the map asks “Download the map?” with its size, **Download (566 MB)** and **Cancel**. Downloading shows a bar with how much has come; Stop download keeps what has come. A stopped download says why in plain words (offline: “This computer is not connected to the internet, so the map can't be downloaded now.”) and **Try again** goes on from where it stopped. The file is checked before it is kept. After Cancel a note at the foot of the map offers **Download the map…**.
- **Countries in more detail, at the first start (CC-099):** after the folders are set up, the start window asks “Which countries do you want in more detail?”. The world map to zoom 8 (about 566 MB) always comes with it when it is not on this computer. A searchable list of countries (Natural Earth), each with its size (“about 62 MB”), measured from the map build at that moment; a ticked country gets zoom 10 and a tick “Even more detail (zoom 11)” with its size. The total (world + countries) is shown, and **Download (about …)** starts one download in the background (world first, then each country; it goes on after a stop); **Skip for now** downloads nothing, and the map then asks at first open. Offline: the sizes from the last time, or none, said plainly. Asked once. Settings › Map storage › **Add countries…** opens the same list (Cancel instead of Skip); each country is then an area there, removed with Remove.
- **Zoom stops at what is downloaded (CC-099):** the map zooms no closer than the world map on this computer goes (zoom 8 at first; a country to 10 or 11; an area added in Map storage goes to street level). At the closest zoom a small line at the foot of the map says “For more detail: **Download more map…**”; it asks first, “Download more map?” with the size of the next level for the whole world (level 9 about 1.0 GB, level 10 about 2.2 GB), with **Download** and **Cancel**, and shows progress, Stop download and Try again as the first download. One level is added at a time, up to zoom 10; then the line is not shown. The map shows “© OpenStreetMap contributors · Protomaps”.
- **Map storage:** what the map uses on disk and where; Download detail for places in my photos (on); Load detail online for other places (on); a list of areas with status, size and Remove (the built-in world map is always kept); a region downloading shows its progress; **Add an area…** for a place to be visited or imported later.
- **Import › Photo filter (CC-101):** Leave out small pictures (switch); Smallest file (KB), 20, "Smaller files are empty or broken, so they are left out."; **Leave out pictures smaller than** 400 pixels and **Ask about pictures smaller than** 800 pixels, both measured along the long side (the old "Smallest picture width × height" row is gone); Squares smaller than; Names left out; A camera's photo is always imported (and is not asked about); Only photos with camera details.
- **General › Archive folders (CC-101):** each choice shows where a photo taken now goes ("2026 / 12 / 26", "2026 / 12-Dec / 26"); Your own pattern's note lists every code and says a part the date does not have becomes 00. The example uses the same English names as filing.
- The other pages (General, Archive and disks, Import, Keys, Accounts, Backup, Advanced) hold the settings already described in Spec 3; they are not drawn.
- **Owners… (CC-102, was People…):** at the foot of the pages, the list of whose photos the archive keeps (Settings › Owners, **Add owner**, rename, remove). "People" is kept for the 4.0 face feature; in 3.0 the word is Owners everywhere (Set owner…, the Whose photos filter, Help).
- **Undo of a setting (CC-102):** every change on the General, Import, Map storage, Backup and Advanced pages is a step in the app's undo history, said as it is made ("Shots taken within: now 10 minutes (was 2 minutes).") and named by Undo ("Undo: Shots taken within 10 minutes → 2 minutes"). Ctrl+Z, in Settings or after closing it, first asks on screen "Undo the last change?" naming the change; **Undo** puts the old value back and says so ("Shots taken within is back to 2 minutes."). The top bar's Undo button names the change in its tip and does not ask. Not yet in the history: the file-name pattern, Features, Keys, Holidays and Archive and disks (which has its own Undo).
- **Backup folder on a drive of this computer (CC-102):** a backup folder under /media/<user>/<drive> that Linux has not opened yet is opened by the app before it says the folder cannot be reached; when it still cannot be opened the page says "The backup drive is not open yet" and "The drive 'Windows-SSD' is not open yet. Open it in Files, then click Back up now again." Back up now asks again first.

![Settings, Features](screens/SettingsFeatures.jpg)

![Settings, Map storage](screens/SettingsMap.jpg)

## Help

![Help, start page](screens/HelpHome.jpg)

- **One Help window** (Help › Help, or F1). Search at the top left, topics below it (Getting started, Importing, Finding photos, Dates and Needs review, Copies and similar photos, Albums and exports, Editing, Map and places, Utilities, Keys), the page on the right.
- **F1 or the ? in any window opens the page about that window.**
- **Pages link into the app:** each ends with a button such as "Open the Import window", and lists related pages.
- **Search** matches page titles and text and shows where each result sits.
- Help is part of the app: it works offline, and the same pages are in the web and phone apps.
- **Keyboard shortcuts** (press ?) lists every key by task. Every key can be changed in Settings › Keys.
- **About PyPhotoOrganizer (CC-102)** is the first line of the contents: the version and build date, the library database and each archive, video, revisions, delete vault and backup folder with where it is on this computer, the settings and log folders, the system, the licence line (not chosen yet, waiting for the original author's OK) and the map credit "© OpenStreetMap contributors · Protomaps". **Copy details** copies the same as plain text for reporting a problem; nothing about the photos.

![A Help page](screens/HelpArticle.jpg)

![Keyboard shortcuts](screens/HelpKeys.jpg)

## Tablet and phone

The tablet and the phone use the same web app as a browser, served by the same engine (Stack decisions SD-01 to SD-05). Layouts follow the screen size; the rules, words and marks are the same as on the desktop.

### Tablet: the full product, search first

A tablet runs the whole of Photo Review, laid out for touch, with search as the main way in.

![Tablet, search](screens/TabletSearch.jpg)

- **A rail on the left:** Search, Photos, Albums, Map, Review, Import, More. Search comes first.
- **Search reads what you type.** Words are matched to places, dates, tags, captions, albums, cameras and original folders; each match becomes a chip ("Place: Italy", "Taken in 2019", "Tag or caption: sunset") that can be removed or tapped to change. More filters opens the same filter window as the desktop. Save as filter works as on the desktop.
- **Photos:** the sidebar sections, the filter bar shortcuts as large chips, the grid and the details panel, as on the desktop. Every touch target is at least 40 px.
- **Touch:** tap to open, press and hold to start selecting, pinch to change the grid size or zoom a photo, swipe for the next photo, pull down to close, swipe up for details. Things that appear on hover on the desktop are always shown.
- **Large photo:** the photo fills the screen with a bar of large buttons: Favourite, stars, Tag, Album, Edit, Share, Map, Red X.
- Editing, Needs review, albums and the map all work. Imports and utilities run on the server; the tablet starts them and shows their progress. With a keyboard attached, the desktop keys work.

![Tablet, Photo Review](screens/TabletBrowse.jpg)

![Tablet, large photo](screens/TabletLarge.jpg)

### Phone: look, search, tag and send in

A phone is for looking, searching, marking and sending photos in, not for editing or the heavy work.

- **Four tabs:** Photos, Search, Albums, Send in.
- **Photos:** by day and place, three across, with a search field at the top.
- **Search:** suggestions as you type (places, albums, tags, saved filters, each with its count), then the matching photos.
- **One photo:** swipe through; Favourite, stars, Tag, Album, Map; swipe up for details. Editing and deleting stay on the computer.
- **Send in:** new photos since the last send, sent as originals to the archive at home, with progress and Pause. Send automatically when charging and on Wi-Fi; Only on Wi-Fi; **Free up space on the phone** (off by default) deletes a photo from the phone only after the archive has checked its copy, the same rule as Move. Wait for my approval and duplicate checks happen at home, as for any import.

![Phone](screens/PhonePhotos.jpg){width=2.6in} ![Phone search](screens/PhoneSearch.jpg){width=2.6in}

![Phone, one photo](screens/PhoneLarge.jpg){width=2.6in} ![Phone, send in](screens/PhoneSendIn.jpg){width=2.6in}

## Light mode

Light is a full theme, not a filter over the dark one. Every surface, line, text colour and accent has its own light value, chosen so text reads as clearly as it does in dark. The rules:

- **Dark is the default look; Match the system is the default setting,** so the app is dark whenever the computer is dark. Dark, Light and Match the system are in Settings › Appearance.
- **Surfaces:** near-white window, white panels, light grey grid background, thin grey lines.
- **Accent:** a deeper version of the same colour (blue #2B7A96 in place of #8FBFD1), so buttons and links stay readable on white.
- **Warnings** keep their meaning: amber, red and green are darkened for white backgrounds.
- **Photos never change.** Badges on photos keep a dark backing so they read on any picture; the red X is the same.
- **Behind photos stays dark grey** in the large view, compare and the edit view unless the operator chooses "Follow the theme", so colours are judged the same way in either theme.
- **Maps** use the same map in both themes.

![Photo Review, light](screens/PhotoReviewLight.jpg)

![A photo with issues, light](screens/PhotoReviewIssueLight.jpg)

![Grouped by place, then day, light](screens/PhotoReviewGroupsLight.jpg)

![Filter window, light](screens/FilterFinalWindowLight.jpg)

![Settling duplicates, light](screens/ReviewDuplicatesLight.jpg)

![Import, light](screens/ImportStartLight.jpg)

![Waiting for approval, light](screens/ImportApproveLight.jpg)

![Album tree editor, light](screens/AlbumTreeLight.jpg)

![Saved filters, light](screens/FilterListLight.jpg)

![Delete marked photos, light](screens/DeleteMarkedLight.jpg)

![Utilities, light](screens/UtilRenameLight.jpg)

![Map, light](screens/MapItalyLight.jpg)

## Choices made during design

These were open in the specs and were decided during design. The operator approved 1 to 21 on 15 December 2026; 22 to 27 were added the same day at the operator's request (theme by system or choice, the tablet as the full product).

1. Filters combine with "and" by default, with "or" and groups available (Spec 3 updated).
2. Filter bar shortcuts: the default five, pins, +, drag, Back to the default five.
3. "Issues" is the name everywhere for the date-quality issue list.
4. Keys 1–5 set stars, 0 clears; thumbnail size moves to Ctrl + and Ctrl −.
5. The selection bar shows only with two or more photos selected. (Replaced by CC-071: the bar is gone; everything is on right-click.)
6. The red X crosses the whole photo.
7. Photos with nothing to group by go last, under "No tags", "No location", "Not rated".
8. Photos dated only to a month or year do not match a narrower date filter.
9. Tags and albums from all copies are added together when copies are merged; photos taken seconds apart keep their own time.
10. Stars and captions that differ between copies: Ask me.
11. Top-level filter albums look in the whole archive only; "within the parent" includes the parent's sub-albums.
12. Refresh and Rebuild of exports act at once.
13. Editing a saved filter shows its effect on every album first; a filter in use cannot be deleted; system filters can only be copied.
14. Add to album leaves out filter albums.
15. Save as album needs where it looks to be chosen.
16. Delete marked is one click with Undo; emptying the vault asks twice and keeps the records.
17. Scheduled utilities use the whole computer and run with Photo Review closed.
18. Import has Copy or Move, Copy the default, with Move deleting only after a verified copy and a finished import (Spec 3 updated).
19. Everything selected or chosen is shown on the right.
20. Photo Review has a menu bar (contents above).
21. The map: world to town level built in, street-level detail downloaded for the areas with photos, live detail when online, and Map storage in Settings.
22. Theme: Match the system is the default setting, Dark is the app's look, and Light is a full tuned theme. Behind photos stays dark grey unless the operator chooses otherwise.
23. The tablet runs the full product, laid out for touch, with search first; the phone looks, searches, marks and sends photos in.
24. Search on the tablet and phone reads plain words into filter chips.
25. Help is built into the app, works offline, and F1 opens the page for the current window.
26. F always means Favourite and Ctrl+F opens the filter window; D always means "throw away". (Replaced by CC-071: X is the Red X, D is Dates.)
27. Settings are saved as they are changed, with no OK button.

## Not designed yet

- **People** (later version).
- The Settings pages General, Archive and disks, Import, Keys, Accounts, Backup and Advanced: their settings are in Spec 3; they will use the same layout as the three drawn pages.

## Open items

- **Duplicate thresholds:** how close two pictures must be for Exact, Normal and Loose, to be tested on real libraries.
- **Underwater fix:** final tuning needs camera originals (ideally with RAW and a dive-computer log).
- **Video playback** (SD-16): settled by CC-075: HEVC, AVI and WMV are converted on play by the computer's own ffmpeg (nothing bundled); without one, Open in my video player and how to get ffmpeg.
- **License:** waiting on the original author's written OK.
- **Ctrl+S and the Spot-check list:** in this design, not in the app. The operator has not decided whether to build them or drop them.
- **Names:** "Delete mark" (tool bar) or "Red X"; "Needs review" is used for two things (the window and its third level).
- **Decisions waiting (audit of 24 December 2026):** should stamped times stay in the file; should a file date close to the import day count as No date; should titles found only in notes files be written into the photo; ship the 3.6 GB map or download it at first start; copy cut-off photos with a warning; should Ctrl+Z on Import and Utilities ask first. **Decided 24 December 2026 (CC-098):** the map is downloaded the first time the map is opened, after asking; Ctrl+Z asks first on Import, Utilities and Albums; the others as recommended.
- **Later:** Print 2, 4 or 6 a page and the contact sheet.

## Changes since 15 December

Decided by the operator from 18 to 20 December 2026 and built in 3.0. The CC numbers are in v2/CONTRACT_CHANGES.md.

- **Keys** (CC-071, CC-073): X is the Red X, D is Dates, Enter is Title, T is Tags, I is All file information, Ctrl+I Import, Ctrl+H Photos, Ctrl+L Albums, Ctrl+U Utilities, Ctrl+P Print, Ctrl+E the tool bar.
- **One right-click menu** (CC-071): the selection bar is gone. Expand all / Collapse all above grouped lists. One tree picker for Move to album folder and Add to album.
- **Right panel** (CC-073, CC-081): marks bar under the photo, Title and Caption, Date, Issues, then folded sections; Quick edits moved to the **tool bar** under the photos.
- **Titles** (CC-071, CC-073): typed in the right panel; View › Titles under photos.
- **All file information** (CC-072): every field in the file, read only.
- **Notes file disagrees** (CC-074): each detail side by side, keep one side.
- **Dates** (CC-063, CC-065, CC-066, CC-068, CC-081, CC-082, CC-084): one meaning of "a date to check" for every count; Quick review has "Accept all N suggested dates"; **Date unknown** with "About when?" (Before 1900, Old photo before 1950, No idea at all) in every date choice; "Date/time never set"; a limit shows as "before 20 Dec 2026".
- **Albums** (CC-062, CC-064, CC-067, CC-069, CC-083): Set as album cover; a source's folders become an album only when "Make an album from its folders" is ticked; such an album opens as Folders or List, photos move between its folders; every album takes photos as a folder does.
- **Videos and Live Photos** (CC-070, CC-075): videos play (converted on play by the computer's own ffmpeg, never bundled); a Live Photo is one item with a LIVE badge; Open in its own window works; the sidebar's Map shows the whole library; Similar photos opens in the main area.
- **Checked out badge and last export** (CC-060, CC-061).
- **Print** (CC-073): one photo a page.
- **Check my library** (CC-079): replaces Check the archive; Apply rotations moves to Advanced with a WARNING.
- **Exports** (CC-080, CC-084): a "birth certificate" in each copy so it is known when it comes back; "Turn photos upright for old photo frames".
- **Import and backup** (CC-077, CC-085, CC-089, CC-091): Import is one time; Watched folders are chosen one by one with their own settings; "Where should your backup go?"; "Wait for my approval" is the feature's one name; counts are photos, a Live Photo once; "Safe to delete the originals" only when nothing was left out.
- **Folders** (CC-078, CC-083): one folder chooser that shows the full path and refuses system and hidden folders; "We can't find your folders" finds a renamed base folder.
- **Choices kept** (CC-087): theme, text size and the like now last after a restart.
- **Undo** (CC-088, CC-090, CC-091): every change has its own Undo step; what cannot be undone says so.
- **Safety copy** (CC-091): a copy of the database the first time each new version opens it.

## Board list

| Canvas page | Board | Play link |
|---|---|---|
| Photo Review: current design | Photo Review: one photo selected | [PhotoReview](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReview) |
| Photo Review: current design | Photo Review: several photos selected | [PhotoReviewMany](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewMany) |
| Photo Review: current design | Photo Review: group by location, then day | [PhotoReviewGroups](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewGroups) |
| Photo Review: current design | Photo Review: photo with issues | [PhotoReviewIssue](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewIssue) |
| Photo Review: current design | Photo Review: old scans, with month, year or no date | [PhotoReviewScans](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewScans) |
| Large photo view | Large photo view | [LargePhoto](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-LargePhoto) |
| Large photo view | Large photo view: details open, with issues | [LargePhotoIssue](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-LargePhotoIssue) |
| Compare copies and similar photos | 1: Issue found, see all 3 | [PhotoReviewSimilar](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewSimilar) |
| Compare copies and similar photos | 2: Compare side by side | [ComparePhotos](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ComparePhotos) |
| Compare copies and similar photos | 3: One kept, blanks filled in | [CompareKeep](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-CompareKeep) |
| Compare copies and similar photos | 4: Two copies that disagree | [CompareCopies](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-CompareCopies) |
| Needs review | 1: One decision for a whole folder | [ReviewFolders](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ReviewFolders) |
| Needs review | 2: Camera clock wrong, move all together | [ReviewProblems](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ReviewProblems) |
| Needs review | 3: Settle the duplicates together | [ReviewDuplicates](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ReviewDuplicates) |
| Needs review | 4: No date anywhere | [ReviewNoIdea](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ReviewNoIdea) |
| Needs review | 5: Duplicate rules you can change | [DuplicateRules](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-DuplicateRules) |
| Edit view | 1: Edit, everything in one panel | [EditView](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-EditView) |
| Edit view | 2: Crop | [EditCrop](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-EditCrop) |
| Edit view | 3: Original and edited, side by side | [EditBeforeAfter](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-EditBeforeAfter) |
| Edit view | 4: A dive selected, press Underwater fix | [UnderwaterStart](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UnderwaterStart) |
| Edit view | 5: Underwater fix on the whole dive | [UnderwaterDive](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UnderwaterDive) |
| Edit view | 6: Underwater fix, touching up one photo | [UnderwaterPhoto](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UnderwaterPhoto) |
| Edit view | 7: Depth map, to see why a photo came out wrong | [UnderwaterDepth](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UnderwaterDepth) |
| Import window | 1: Start an import | [ImportStart](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportStart) |
| Import window | 2: Import running | [ImportRunning](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportRunning) |
| Import window | 3: Waiting for approval, Wait for my approval on | [ImportApprove](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportApprove) |
| Import window | 4: Import history | [ImportHistory](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportHistory) |
| Import window | 5: Waiting for approval, similar shots | [ImportSimilar](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportSimilar) |
| Import window | 6: Waiting for approval, copies | [ImportCopies](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportCopies) |
| Album tree editor | 1: Album tree, a filter album | [AlbumTree](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AlbumTree) |
| Album tree editor | 2: Changes waiting to be written | [AlbumChanges](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AlbumChanges) |
| Album tree editor | 3: New album, filter not finished | [AlbumNew](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AlbumNew) |
| Album tree editor | 4: Hand-picked album with suggestions | [AlbumHandPicked](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AlbumHandPicked) |
| Album tree editor | 5: Filter album grouped into sub-albums | [AlbumGrouped](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AlbumGrouped) |
| Album tree editor | 6: Export to a photo frame | [AlbumExport](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AlbumExport) |
| Saved filters and Add to album | 1: Saved filters, one used by an album | [FilterList](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterList) |
| Saved filters and Add to album | 2: A system filter, locked | [FilterSystem](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterSystem) |
| Saved filters and Add to album | 3: Changing a filter, with what it does to albums | [FilterEdit](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterEdit) |
| Saved filters and Add to album | 4: Deleting a filter that albums use | [FilterDelete](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterDelete) |
| Saved filters and Add to album | 5: Add to album, from a Photo Review selection | [AddToAlbum](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AddToAlbum) |
| Saved filters and Add to album | 6: Save as album, from the filter bar | [SaveAsAlbum](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-SaveAsAlbum) |
| Delete marked photos | 1: Delete marked photos, a last look | [DeleteMarked](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-DeleteMarked) |
| Delete marked photos | 2: Two photos unmarked before deleting | [DeleteKept](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-DeleteKept) |
| Delete marked photos | 3: The delete vault, restore or erase | [DeleteVault](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-DeleteVault) |
| Utilities window | 1: Utilities, a utility with a preview | [UtilRename](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UtilRename) |
| Utilities window | 2: Last run found problems, scheduled weekly | [UtilCheck](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UtilCheck) |
| Utilities window | 3: A utility running | [UtilRunning](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UtilRunning) |
| Map and location review | 1: Map, bubbles by place | [MapItaly](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-MapItaly) |
| Map and location review | 2: Zoomed in, a bubble opened | [MapTuscany](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-MapTuscany) |
| Map and location review | 3: Location review, positions from a phone track | [MapLocations](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-MapLocations) |
| Settings | 1: Settings, Appearance (theme switches live) | [SettingsAppearance](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-SettingsAppearance) |
| Settings | 2: Settings, Features | [SettingsFeatures](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-SettingsFeatures) |
| Settings | 3: Settings, Map storage | [SettingsMap](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-SettingsMap) |
| Help | 1: Help, start page and search | [HelpHome](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-HelpHome) |
| Help | 2: Help, a page with a link into the app | [HelpArticle](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-HelpArticle) |
| Help | 3: Keyboard shortcuts (press ?) | [HelpKeys](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-HelpKeys) |
| Tablet | 1: Tablet, search reads what you type | [TabletSearch](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-TabletSearch) |
| Tablet | 2: Tablet, the full Photo Review | [TabletBrowse](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-TabletBrowse) |
| Tablet | 3: Tablet, large photo | [TabletLarge](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-TabletLarge) |
| Phone | 1: Phone, photos | [PhonePhotos](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhonePhotos) |
| Phone | 2: Phone, search | [PhoneSearch](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhoneSearch) |
| Phone | 3: Phone, one photo | [PhoneLarge](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhoneLarge) |
| Phone | 4: Phone, send photos in | [PhoneSendIn](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhoneSendIn) |
| Light mode | Photo Review, light | [PhotoReviewLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewLight) |
| Light mode | Album tree editor, light | [AlbumTreeLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-AlbumTreeLight) |
| Light mode | Import, light | [ImportStartLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportStartLight) |
| Light mode | Photo Review, a photo with issues, light | [PhotoReviewIssueLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewIssueLight) |
| Light mode | Grouped by place, then day, light | [PhotoReviewGroupsLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-PhotoReviewGroupsLight) |
| Light mode | Filter window, light | [FilterFinalWindowLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterFinalWindowLight) |
| Light mode | Settle the duplicates, light | [ReviewDuplicatesLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ReviewDuplicatesLight) |
| Light mode | Waiting for approval, light | [ImportApproveLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-ImportApproveLight) |
| Light mode | Saved filters, light | [FilterListLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterListLight) |
| Light mode | Delete marked photos, light | [DeleteMarkedLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-DeleteMarkedLight) |
| Light mode | Utilities, light | [UtilRenameLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-UtilRenameLight) |
| Light mode | Map, light | [MapItalyLight](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-MapItalyLight) |
| Filter: chosen design | Filter bar: your five shortcuts | [FilterFinal](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterFinal) |
| Filter: chosen design | Marks shortcut open | [FilterFinalMarks](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterFinalMarks) |
| Filter: chosen design | Filter window open | [FilterFinalWindow](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterFinalWindow) |
| Filter: chosen design | Choosing what is on the bar | [FilterFinalAdd](https://claude.ai/artifact/GVCbd3iDQXo8SC4wmHYi3P#play-FilterFinalAdd) |
