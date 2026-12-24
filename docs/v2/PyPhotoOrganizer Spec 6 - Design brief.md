# 6 · Design brief

The brief to give Claude Design, together with screenshots of today's two windows. The design sets the look and layout that the screen modules (C14, C15 and L2 in tab 5) are built to in React with TypeScript. The Claude Design mockups are web pages, and the screens follow them closely.

**Finished designs.** The screens designed from this brief are recorded in Spec 7 – Screen design, with screenshots and the canvas link. Where Spec 7 differs from this brief, Spec 7 is the approved version.

## What to ask for

**What it is.** A clean-up and extension of today's app, not a new design. Keep the existing layout, especially Photo Review's three panels (filters on the left, grid in the middle, preview and details on the right), make it calmer and more professional, and add the new parts of version 2 in place.

**Why.** Today's look is Claude Code's default style: emoji tab labels, a bright "vibrant blue" with emerald, amber and sky accents, and dialogs for everything. The layout itself is close to what version 2 needs, and the operator values fast, efficient screens over novelty.

**Outcome.** One consistent, professional look for every window, with all version 2 features placed, ready for Claude Code to match.

## Design rules

- **Dense, one-screen views.** No whitespace-heavy layouts and no scrolling to find controls. Show as much useful information as fits, like a professional desktop tool.

- **Keyboard first.** Every common action has a key, shown in menus and tooltips: F favourite, D red X, Delete delete now, C correct date, R rotate, E edit, Space large preview, 1 to 5 stars and 0 to clear them, Ctrl + and Ctrl − thumbnail size (three sizes, as zoom works in a browser; Ctrl 0 goes back to medium), Ctrl+K search. Space or a double-click opens the large view wherever a photo is shown.

- **Controls are never greyed out.** A control that cannot act is hidden, and a feature switched off on the Features page hides everything that belongs to it.

- **One look everywhere.** Photo Review, its preview window, the Import window, the Utilities window and every dialog share the same layout grid, colours, type, icons and keys.

- **Calm, neutral palette** with one accent colour, light and dark modes, and status colours only where they carry meaning: review levels, the red X, favourite, export status.

- **Plain text labels and simple line icons**, no emoji.

- **Photos first.** The chrome stays quiet so the images stand out; dark mode is the default for the grid and preview.

- **One web UI on every device.** The same screens run on the desktop in the app's own window, in a browser, on tablets and on phones. Phones and tablets show a smaller layout of the same screens for viewing, browsing, searching, tagging and sending photos in; editing and review decisions stay on the desktop.

## Screens

### 1. Photo Review main window (the heart of the app)

- **Sidebar (left)**, collapsible sections, each node with its photo count: Pinned; Library (all photos, recent imports, undated); Needs review; Archive folders; Original folders; Albums (tree, with export badges and a lock for protected albums); Saved filters; Tags; Ratings and colours; People (later); Map; Trash and duplicates.

- **Tabs** across the top of the main area: each sidebar node opens in its own tab, with its own filter bar and grid. Tabs can be pinned.

- **Filter bar** above the grid: date and period, holiday, location, original folder, tags, albums, ratings, colour labels, favourite, red X, date quality and issue type, with any number of conditions. Save as filter and Save as album buttons.

- **Grid:** thumbnails at three sizes, with small overlays for favourite, rating, colour label, review level, edited and stack. A red X is drawn large across the whole photo. Grouping headers: year, month, day, holiday, location, original folder, camera, import session, album, tag, rating, colour label, date level, issue, duplicate group, camera batch or time cluster, with an optional second level shown as smaller headings (Spec 3, Results and grouping). Multi-select with Shift and Ctrl.

- **Preview and details (right):** a large preview with zoom, and the evidence panel below in fold-open sections: dates found and their sources with the Date Score, location and how it was set, tags, albums (full paths), copies and the kept copy, file and camera details. The preview can be pulled out into its own window. In the large preview the marks also sit on the photo, in the same corners as in the grid, and can be clicked there.

- **Quick actions** on the preview and for a selection: Quick Fix, red-eye, straighten, rotate, edit, favourite, red X, delete, correct date, add to album. Each is one click and shows its key.

- **Selection bar** when photos are selected: the count and the most used actions.

- **On a phone:** the grid, the large view, search and tags in one column; the sidebar becomes a menu; thumbnails are smaller files so the grid loads quickly on a slow connection.

### 2. Needs review

- The review lists (dates by level, before 1900, problems, places disagree, file and sidecar disagree, spot-check, location review) as sidebar nodes. Duplicates and Similar photos are in the same list.

- Group by folder, duplicate group, camera batch or time cluster, with "apply to the whole group". The photos of a group show together with a tick on each, and one decision settles all the ticked ones (Spec 3, One decision for each group). Duplicates with nothing to choose are settled together with one button (Spec 3, Settling duplicates together).

- The evidence panel is central here: every date found, which sources agree, and the suggested date, with Accept and Correct date.

### 3. Edit view

- Opens from the preview: a large image, a before-and-after toggle, and a compact side panel with Quick Fix, red-eye, straighten with Auto Straighten, crop with aspect presets, brightness, contrast and saturation, and Underwater fix: This photo or Whole dive, water type, depth, strength, warmth, tint and a depth map. Whole dive shows every photo of the dive at once. A list of the changes made, each removable. See Spec 3, The edit view.

- It must be clear that edits never change the original: a Revert to original action and a small edited indicator.

- No refresh button: the picture updates as a slider moves. Underwater fix shows a progress bar while it works out the depth map the first time a photo is opened, and the depth model is downloaded, with a progress bar, the first time the fix is used.

### 4. Album tree editor (today's Manage Albums)

- Left: the album tree with + Album, rename, drag to move, delete, Protect and Pin.

- Middle: the selected album's settings: how it gets its photos (hand-picked, filter or none), saved filter and where it looks, grouping, Write as tags, suggestion filter, export settings.

- Right: a live preview of the album's photos and of the change being made.

- Bottom: Write and Discard for the draft, and the impact of the change before it is written.

### 5. Saved filters window

- A list of saved filters, system filters first and locked, with New, Edit, Copy, Rename, Delete and Used in.

### 6. Delete marked photos

- Every photo with the red X in a grid for a last look, with the count, the option to unflag any photo, and one Delete button that moves them all to the delete vault.

### 7. Import window

- Replaces today's seven emoji tabs with one clear flow: choose sources (with Review before archive as a checkbox per import), import settings, progress, and import history. What to skip holds folder names, the smallest file size, sub-folders and one file-type choice, Skip videos; files that are not photos or videos are always skipped and listed in import history. Progress shows files already in the archive, copies found and similar groups as it goes.

- Import speed: Background, Normal (the default) and Full, all gentle on the computer; a scheduled overnight import uses the whole machine.

- Staging approval, when review is on: the import's photos in their date layout, with approve, reject and correct date. Three views: By date; Similar shots, to keep the best of each burst and decide on photos that look like one already in the archive; and Copies, for files found twice in the import and files already in the archive. The sharpest shot is marked as a suggestion and never chosen for the operator.

### 8. Utilities window

- A list of utilities down the left, grouped as Import, Archive maintenance, Dates and places, and Export and backup. The selected utility on the right with its settings, a preview where it has one, Run now and Schedule, and its last run and result.

### 9. Map and location review (later)

- A world map with photo bubbles that split as you zoom, a date slider, and Use visible area as filter.

- The location review window: suggestion groups on the left, the map in the centre with solid pins for known positions and hollow pins for suggestions, thumbnails at the bottom, and Accept, Move, Set place, Reject and Skip.

### 10. Small windows

- The Features page (one switch per optional feature), settings, the compare view for copies and similar photos (all of them side by side with locked zoom, one column per photo, and what happens to the kept photo's details before anything changes; Spec 3, Comparing before choosing), and the Google Photos sign-in state.

## What to hand Claude Design

1.  This brief.

2.  Screenshots of today's Import window and Photo Review window.

3.  Tab 4 (Terms), so every label uses the spec's words.

Ask for the Photo Review main window first, in light and dark, then Needs review and the Edit view, then the rest in the order above.
