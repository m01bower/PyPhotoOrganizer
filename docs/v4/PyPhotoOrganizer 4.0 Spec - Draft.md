# PyPhotoOrganizer 4.0 specification (first draft)

**Spec format:** Markdown is the master format for all specs from 24 December 2026; Word and PDF are no longer used.

24 December 2026. First draft for the owner to read and correct. Nothing here is built. 3.0 is still in testing and ships as it is.

**Updated 24 December 2026** with the owner's new decisions (events are not similarity; moving events; stack starting values from the trial; 3.0 fixes approved). The full feature list with IDs, tests and a completion checklist now lives beside this draft: *4.0 Feature list*, *4.0 Testing requirements*, *4.0 Completion checklist*, *4.0 Technical specification*, *4.0 Build and design specification*, *4.0 UX changes*. The feature list is the master list of IDs.

**How to read this.** Each area has a table. Every row has an ID, *What*, *Why*, *Outcome* and a *Status*:

- **Decided**: the owner has said yes (the date is in the requests checklist).
- **Proposed**: the architect's suggestion. It is not approved until the owner says so.
- **Open**: a question still to answer. All open questions are collected in the last section.

The detail behind stacks, search and culling (conflicts with 3.0, licence sources, the culling maths, the test plan) is in *PyPhotoOrganizer stacks, search and culling - review and plan* (23 December 2026), called **"the review"** below. This draft does not repeat it.

Words used:

- **Stack**: photos of the same moment shown as one, with a **cover** photo on top.
- **Suggested reject**: the app's own mark on a clearly bad photo. It is never a star, colour label, favourite or red X.
- **Revision**: another version of the *same* photo (an edit). A revision is never a stack.
- **Library**: one database, its archive disks, its delete vault and its backup.
- **Setting-up person**: whoever sets up a library. Often the owner, sometimes someone helping a family member.

---

## 1 Purpose and principles

**Purpose.** 4.0 turns a large library into *moments* that are easy to find and easy to clean up, on the computer, on a small home server and on the phone, without handing the photos to Google or Apple.

**Users.** Families, including people of about 70. Every screen must be clear the first time it is seen. Words, not icons alone. Large touch targets. No jargon.

### 1.1 The 3.0 rules that stay in 4.0

| ID | Rule | Status |
|---|---|---|
| P-01 | **Originals are never changed.** The archive file is a byte-for-byte copy. Edits are instructions or new versions, never pixels written over the original. | Decided (3.0) |
| P-02 | **Undo.** Every change a person makes can be undone, and the screens say when something cannot be. | Decided (3.0, CC-091) |
| P-03 | **Approval before writing.** Nothing is written into a photo file or filed into the archive until a person approves it (or switched that approval off on purpose). | Decided (3.0) |
| P-04 | **Nothing is deleted automatically.** No job, setting, schedule, model or learning step can delete, move to the vault or purge a photo. | Decided (3.0; CULL-09) |
| P-05 | **The app never sets stars, colour labels, favourites or the red X by itself.** These always mean "a person chose this". The app's opinions live in their own marks (suggested reject, suggested pick, suggested event, suggested face name). | Decided (3.0; CULL-04) |
| P-06 | **One delete path for everything.** Red X → *Delete marked photos* → delete vault → emptied only when a person empties it (the record is kept). Culling, phone deletes and manual deletes all use it. | Decided 2026-12-24 (Q11) |
| P-07 | **Suggestions are explained.** Every suggestion says why ("eyes closed", "same day and place"). | Decided |
| P-08 | **Private by default.** Models run on the user's own computer or server. No photo or voice recording leaves the user's control unless they choose a cloud service. | Decided |
| P-09 | **Simple first.** New features must stay simple to understand, to clean up after and to change the rules of. A setting that needs a manual is a design fault. | Decided 2026-12-24 (Q13) |
| P-11 | **Events are not similarity.** An event is what you were doing (hours or days, can move hundreds of miles); a stack is look-alike photos taken moments apart. Separate logic, tables, settings and screens. A stack always sits inside one event. | Mixing them gives either giant stacks or chopped-up events. | Decided 2026-12-24 |
| P-10 | **Learn within limits.** Where the app learns from a person's choices, it stays inside fixed limits, says in plain words what it has learnt, and has *Back to the standard rules*. | Decided 2026-12-24 (Q15-16, Q18) |

---

## 2 Stacks

A closed stack behaves as one photo everywhere. Opening it is always deliberate, and it is obvious when one is open. Detail: the owner's design (STK-01 to STK-07) and the review, sections 1-2.

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| STK-01 | Like photos (same moment) are shown as one closed stack with its cover on top. | 10 to 20 shots per moment bury everything else. | The library reads as moments. | Decided |
| STK-02 | A stack is drawn as fanned card edges behind the photo, with the count. Clicking or tapping the edges opens it. Replaces 3.0's corner badge. | It looks different from a badge, so it can act differently. | Nobody has to learn which badge opens a stack. | Decided |
| STK-03 | Every badge (stars, label, favourite...) edits only its own value and never opens a stack. | One control, one job. | "A badge edits this" is always true. | Decided |
| STK-04 | Left/right go to the next *item*. A closed stack is one item. | Paging through 25 near-identical shots is tedious. | One press, one new moment. | Decided |
| STK-05 | Inside an open stack, left/right move through its photos. Past the last one, the view leaves the stack and goes to the next item **in the current order** (by date when browsing by date; in a search, the search's own order). | Never trap the user. | Browsing flows on. | Decided (order part: Q17, 2026-12-23) |
| STK-06 | While a stack is open, a tinted frame surrounds the photo and a strip reads "4 of 14". Both vanish on leaving. | People must always know where they are. | It is obvious when a stack is open. | Need Decided; the look is Proposed |
| STK-07 | A *Show stacks* switch. Off: every photo is its own item. | Some people want to see everything. | Same keys, no special cases. | Decided (separate view switch: Proposed, review Q3) |
| STK-08 | A stack is a lasting thing, not a to-do item. Choosing photos in it does not end it. (3.0 treats a stack as "open" until settled.) | Moments stay moments after clean-up. | Stacks keep working years later. | Proposed (review Q4) |
| STK-09 | **What "alike" means starts broad and is tightened by the person and by learning.** First signals: the same place (GPS / place name), the same day, how tightly in time the photos were taken (a burst of seconds, or a setting over some minutes), and look-alike (picture fingerprint). | 3.0 only catches bursts seconds apart. Real "same moment" clusters span minutes and angles. | Stacks match how people really shoot. | Decided (Q18) |
| STK-10 | The person can adjust likeness with a few plain controls ("Tighter / Looser", time gap, "same place only"), see a preview of how many stacks result, and undo. | Libraries differ: a dance hall every week is not a holiday. | People can fix bad stacks without a manual. | Decided in principle (Q18); controls Proposed |
| STK-11 | The app learns likeness from what people do: splitting a stack, adding a photo to one, merging two. It stays inside limits and says what it learnt (P-10). | No fixed rule fits every library. | Stacks get better with use. | Decided (Q18) |
| STK-12 | Stacks are only for like photos. An edit, an edited copy, a Live Photo's clip and a motion photo's clip are **parts of one photo**, never stack members. | Keep "same photo" and "like photos" apart. | A stack never holds a photo and its own edit. | Decided (Q24) |
| STK-14 | **Starting values** (stack trial on the owner's library, 24 Dec 2026): time apart 2 min; alike 14 of 64 (Normal; Strict 10, Loose 18); same camera off; never stack two photos more than 1 km apart when both have GPS; a stack spans at most 10 min. | The trial's best balance; 10 s / 10 (3.0) was too tight, 18+ joined different pictures. | Good stacks from day one. | Proposed (retest on the other libraries, especially the ~90,000-photo one with hundreds of near-identical photos) |
| STK-15 | **Versions first**: near copies (under 3 s apart, alike ≤ 4, one a copy, export or with no camera) are versions of one photo, not a stack. About half of the trial's stacks were such copies. | Q24. | Stacks hold only real look-alikes. | Proposed |
| STK-16 | **Batch stamps**: 5+ photos at one exact second that are not one camera's burst are treated as date only. Scans with no time stack only on the same date or roll/folder and alike ≤ 10. | Scanned slides stamped with one second. | No false stacks of scans. | Proposed |
| STK-17 | Pairs at alike 15-18 within 30 s are shown as "might also belong", never stacked alone. | Where the owner's answers teach most. | Learning data. | Proposed |
| STK-13 | Stack likeness is tested on several real libraries (the owner's, a second household library, an old scanned family collection, and later a family member's ~90,000-photo library), and retested several times during 4.0. Tests run on copies; the photos are read only. | Defaults must come from real libraries, not guesses. | Starting values that fit real shooting. | Decided (Q18); the values are Open |

**Controls in the large view** (from the owner's design): swipe or arrow left/right = next item; tap the edges, swipe up or Up = open; swipe down, Down or Escape = close; double-tap = zoom (never opens a stack). In the grid, Up/Down keep moving rows. Which key opens a stack in the grid is Open (Enter already means Title in 3.0; review Q2).

---

## 3 Culling (clean-up suggestions)

The app suggests, the person decides. Culling compares photos only with others **in the same stack**. Detail of the scoring rule, the small-stack limits and the tests: the review, section 5.

### 3.1 What culling does

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| CULL-01 | Culling compares photos only inside a stack, never across the library. | Near-identical shots give a fair comparison. | A wrong guess costs one of many similar shots, never a unique photo. | Decided |
| CULL-02 | Each photo gets a 0-100 score for **faults only**: blur, exposure, eyes closed, heads cut off, people missing. | Faults can be checked. Taste cannot, yet. | Suggestions people can verify at a glance. | Decided (Q26) |
| CULL-03 | **Faults combine, with shares.** One fault alone may not be enough; several together, or a fault on most people, are. Examples: everyone's eyes closed = bad; blurred = bad; two of three heads cut off = bad; one blink among five people only lowers the score. | Real bad shots are usually a mix. | Fewer silly suggestions, more real ones. | Decided (Q15-16) |
| CULL-04 | **Relative rule.** A photo becomes a suggested reject only when it scores well below the good photos in its stack (for example under 50 while several score 80+). A stack where all photos are alike loses nothing. | "Bad" only means something next to "good". | No suggestions in stacks with no clear winner. | Decided (2026-12-23) |
| CULL-05 | **Small stacks are protected.** 2 photos: at most 1 suggested reject. 3 photos: at most 1, or 2 only if both are unviewable (so blurred or dark nothing can be seen). At least one photo always survives. | A small stack is often all there is of a moment. | Never "most of a moment" thrown out. | Decided (2026-12-23) |
| CULL-06 | **"Really only one."** When all but one photo are near worthless (about 10 against 90), they are greyed and the card edges read "1 good of 3". | Shows the person there is really only one photo of that moment. | Quick, confident clean-up. | Decided (2026-12-23) |
| CULL-07 | **Limits plus learned levels, no hard-coded rules only.** The app starts from standard levels, learns from the person's Accept and Dismiss choices, stays inside fixed limits, and shows "What the app has learnt" with *Back to the standard rules*. | No fixed number fits every library. | Suggestions match this library over time. | Decided (Q15-16) |
| CULL-08 | The reason is always shown on the photo ("eyes closed", "blurred"). | People trust a verdict they can check. | Fast, confident review. | Decided |
| CULL-09 | The best photos are ranked; the top one becomes the cover ("suggested pick"). A cover the person chose is never replaced. | The cover should be a good shot. | Nothing lost if the guess is wrong. | Decided |
| CULL-10 | Taste (smiles, "nicest" photo) is **not** used to suggest rejects. Later, taste may be learned from the library owner's own choices, as ranking only. | Taste is personal. | No photo is suggested away because of someone else's taste. | Decided (Q26); taste learning Open (later) |

### 3.2 What the person sees and does

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| CULL-11 | Suggested rejects are shown **dimmed**, last in their stack, with the reason. | Dimmed pushes people to clean up, while they are still there to rescue. | Garbage is obvious. | Decided (Q12) |
| CULL-12 | A *Hide suggested rejects* switch removes them from view. | Some want only the good shots on screen. | A stack of 100 can show as 20. | Decided (Q12) |
| CULL-13 | **Accept** a suggested reject = it gets the red X, as the person's own act. **Dismiss** = the app's mark goes away. Nothing is deleted; deleting is P-06's path. | One delete path, always recoverable until the vault is emptied. | No second way to delete. | Decided (Q10, Q11) |
| CULL-14 | Accept all in **one stack** is one easy button. | Most clean-up happens one moment at a time. | Fast and safe. | Decided |
| CULL-15 | Accept all **across the whole library** is allowed, once the person trusts it. Only the suggested rejects are included; protected photos are skipped. A **severe warning, confirmed twice**, says how many photos get the red X, that they then go to the delete vault only when *Delete marked photos* is run, and that accepting per stack is easy. | People should not be stopped from doing what they want, but must know it leads to deletion. | Thousands of bad shots cleared in one decision, knowingly. | Decided (Q10) |
| CULL-16 | **Protected photos** (favourites, rated or labelled photos, photos with edits) are never included in an *Accept all*. They can still be accepted one at a time. "Protected" is about culling only; it is not a "keep forever" mark. | A person's own choices outrank the app. | Bulk clean-up never touches what someone cared about. | Decided (Q20) |
| CULL-17 | Order inside an open stack: suggested pick, then the okay ones by score, then suggested rejects. The person's own choices override it. | People can stop looking when photos stop being useful. | Quick reviews. | Decided |

### 3.3 When culling runs, and re-runs

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| CULL-19 | The setting-up person chooses **when** culling runs: (a) at import, inside each new stack; (b) as a batch, when they start it (or on a schedule); (c) when a person opens a stack. Import never waits for it. | Different libraries and people work differently. | Culling fits the person's routine. | Decided (Q30) |
| CULL-20 | A **full re-run** (started by a person) re-judges every photo, including ones dismissed before: with new, better photos in a stack, a dismissed one may now be worth suggesting again. Photos with the red X stay as they are. | People asked for a fresh look. | Re-runs mean what they say. | Decided (Q9) |
| CULL-21 | Without a full re-run, only **new** photos are judged; earlier Accept and Dismiss choices stay. New photos can also simply be handled by hand. | People should not have to re-check old decisions every import. | Earlier work is respected. | Decided (Q9) |
| CULL-22 | Running, repeating or switching off culling never moves, deletes or marks a file. Switching it off hides its suggestions; switching it on shows them again unchanged. | P-04, P-05. | Culling is always safe to try. | Decided |

### 3.4 Settings (one simple card)

| ID | What | Status |
|---|---|---|
| CULL-23 | One card, *Clean-up suggestions*: **On/Off**; **How strict**: Gentle / Standard / Deep; **What counts as bad**: ticks for blurred, too dark or bright, eyes closed, heads cut off, people missing; **When**: at import / when I start it / when I open a stack; **What the app has learnt** in plain words, with *Back to the standard rules*. Nothing else on the main card. | Decided in principle (Q13); exact words Proposed |
| CULL-24 | Starting numbers (gap 30, "under 50", Gentle 40 / Standard 30 / Deep 20, two good photos needed) are tuned on the test libraries before release. Culling is on by default only when its suggestions agree with the owner's own choices at least 95 in 100 on about 300 real stacks. | Proposed (review 5.6, Q16, Q21) |

---

## 4 Sentence search, search everywhere and voice

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| SRCH-01 | The search box takes a plain sentence ("the kids on the beach at sunset") as well as keywords. A local picture-and-text model matches the meaning. This is **the main way to search**. | People do not know they can ask for more than "cat". | Photos found with no tagging. | Decided |
| SRCH-02 | Dates, places, people, albums, cameras and folders in the sentence become ordinary filter chips that can be seen and removed; the remaining words go to the model. 3.0's plain-words reader already does most of this. | "Dinner in Nerja last summer" mixes scene, place and time. | One sentence searches everything, and the person sees what was understood. | Proposed (review Q7) |
| SRCH-03 | Results show the top matches first, one tile per stack ("18 matches"), with the best match on top **for that search only** (the stored cover does not change). A line reads "Fewer good matches below". | One moment should not fill the page. | Results show different moments. | Proposed (review Q5-6) |
| SRCH-04 | In search results a stack is one item; Next/Previous follow the search's own order (by date if sorted by date, by best match if sorted by match). | Predictable movement. | No surprises after a search. | Decided (Q17) |
| SRCH-05 | **A search box in every window that shows photos** (grid, album, event, open stack, person, map area, filter result, duplicates, import approval). It searches **in that window first** and says so ("Searching in: Album › Italy"). **Search everywhere** is one click. | People search where they are. | No lost context. | Decided (Q28) |
| SRCH-06 | The model runs on the user's computer or home server and is downloaded when first switched on. If it is off or still working, the box says so and keyword search still works. | Privacy and a small installer. | No photo leaves the user's control. | Proposed (review Q8) |
| SRCH-07 | **Voice is a way of typing, not another kind of search.** Every search box has a microphone button. Words appear in the box, large, and can be corrected before searching. | Many people find talking easier than typing. | Search for everyone. | Decided (Q27) |
| SRCH-08 | The microphone uses the **operating system's own dictation** where it exists: phone keyboards (iPhone, Android), Windows voice typing (Win+H), macOS Dictation. | It is already there, private settings are the user's, and nothing extra to install. | No model forced on anyone. | Decided (Q27) |
| SRCH-10 | **3.0 already gets Whisper voice typing** (owner, 24 Dec 2026): a microphone in search, Title, Caption and Tags, model downloaded on first use, offline. 4.0 keeps it as the desktop/Linux voice tool and puts the microphone in every text box. | The owner uses voice more and more. | Voice now, not only in 4.0. | Decided |
| SRCH-09 | **Linux** has no built-in dictation on the common desktops. The app offers an **optional install of a tool of the user's choice** from a short suggested list (for example a whisper.cpp-based one, which runs fully offline), and uses it when present. Without one, the button explains how to add it. | Linux users get voice too, without the app choosing for them. | Voice on every system, nothing forced. | Decided (Q27); the suggested list is Proposed |

---

## 5 The Find window

One window to find photos by **who, what, when, where and which event**, with plain scrolling as the fallback.

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| FIND-01 | **By person**: face tiles of named people; with, without, or a group (all of / any of). | Most searches are about people. | "Mum and Dad, without the kids" in two taps. | Decided (2026-12-20) |
| FIND-02 | **By what is in it (scene)**: suggested scenes (beach, snow, birthday cake...) from the picture-and-text model, plus the sentence box. | People remember what they saw. | Find without tags. | Decided |
| FIND-03 | **By event**: event cards (title, date, place, cover, count). | Families remember occasions. | "Grandma's 80th" in one tap. | Decided |
| FIND-04 | **By album**: as 3.0. | Kept. | No change. | Decided |
| FIND-05 | **Event time line**: a scroll bar of events stacked by date, from oldest to newest; dragging it jumps through years by event. | Scrolling 90,000 photos by thumbnail is hopeless. | Years crossed in seconds. | Decided |
| FIND-06 | **Everything**: plain scroll through all photos, with stacks closed. | Some people just browse. | Always there. | Decided |
| FIND-07 | Every tab combines with place, date and the sentence box (filter chips). | One way of combining everywhere. | "Beach, with the grandkids, 2019-2021". | Proposed |

---

## 6 Faces and people

Picasa-style: every face found and boxed; names confirmed by a person; searchable with or without.

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| FACE-01 | Every face in a photo is found and boxed (3.0 already finds faces with YuNet, but does not keep or name them). | Faces are the base of "who". | Each face is a thing you can name. | Decided |
| FACE-02 | Faces that look alike are grouped and offered for naming. **Confirm** and **Not this person** are equally easy, one tap each. | Wrong guesses must be as easy to fix as right ones. | Fast, accurate naming. | Decided |
| FACE-03 | One person, many ages: a toddler and a teenager can be merged into one person once, and stay merged. | Recognition splits people by age. | One person, a whole life. | Decided |
| FACE-04 | **People are one list.** The 3.0 People table (whose photos are whose) and the people in photos are the same people, kept in one place, with a mark for who can own photos. | No second list to keep in step. | A person is named once. | Proposed |
| FACE-05 | Search **with** a person, **without** a person, or a **group** (all of / any of), combinable with place, date, event and sentence. | The owner's main people searches. | "All four grandchildren together". | Decided |
| FACE-06 | **Read names other tools already put in files at import**: MWG face regions (the standard used by Lightroom, digiKam and others), Microsoft face regions, the IPTC "person in image" list, Google Takeout people lists, and Picasa's `.picasa.ini` face lines. | Years of naming work must not be redone. | Names arrive with the photos, as suggestions to confirm. | Decided |
| FACE-07 | **Picasa names**: a `.picasa.ini` stores a contact number per face; the name is in the same file's contacts list or in Picasa's own `contacts.xml` on the old computer. The app reads both; it asks the person to point at `contacts.xml` if the old computer's Picasa folder is available. | Picasa faces are useless without names. | Old Picasa naming comes back. | Decided (reading); how to find `contacts.xml` Proposed |
| FACE-08 | Approved names are kept **in the database and written into the file** as MWG face regions, sized and turned correctly (Spec 3 already warns that a wrong size or turn puts boxes on the wrong faces). Writing follows P-03 (approval) and 3.0's write-to-files job. | Any future program can read them. | Names outlive the app. | Decided |
| FACE-09 | Names read from files that disagree with the app's grouping are shown as a question, never silently overwritten either way. | Old tools were sometimes wrong. | The person settles conflicts. | Proposed |

---

## 7 Events

**Events are not similarity (P-11).** An event is what you were doing; it is not split because photos stop looking alike. The owner's library is mostly events; a family member's will have hundreds of very similar photos (stacks). Detail: *4.0 Technical specification*, section 3.2.

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| EVT-01 | At import, photos are grouped into **possible events**, kept in a holding list. (Changed 24 Dec: grouped by long breaks and by movement, not by "same day and same place".) | Families shoot occasions. | Events appear without work. | Decided |
| EVT-02 | **Decide later.** A possible event waits until a person decides: it is one event (title it), tag it, or make it an album if big. Once decided, its photos leave the holding list. 3.0's unused *album candidates* tables become the holding list. | No pressure at import time. | A calm to-do list. | Decided |
| EVT-03 | **Browse by event**: one swipe jumps the whole event (a 200-photo wedding = one swipe), like a stack one level up. | Moving through a life, not files. | Fast browsing. | Decided |
| EVT-04 | Events become albums often; an event can be tagged, titled and stacked, and search uses all of it. | One thing, many uses. | Search finds "the wedding". | Decided |
| EVT-05 | Clues already collected in 3.0 (folder words, keywords, Picasa and XMP event names, album names, holidays) suggest the event's title. | They are already in the database, unused. | Most events arrive with a sensible name. | Proposed |
| EVT-06 | **A long break starts a new event**: roughly 2-6 hours, never minutes. The default is chosen by testing (the trial's 4 h is the first candidate: 638 events on the owner's library, against 576 by calendar day). | You are still doing the same thing for hours. | Events match real occasions. | Decided (range); default Open |
| EVT-07 | **Events move.** A hike (5-10 miles in a day), a bike ride, a road trip (hundreds of miles over days) is one event. Distance alone never splits an event; GPS is used to see travelling vs. staying. | Nearly every modern photo has GPS. | A road trip is one trip, not 40 events. | Decided |
| EVT-08 | **Split on coming home or a long stay elsewhere.** Returning home ends an event or trip. An overnight stop at a new base starts a new *day* of the same trip. | Home is the natural end of an outing. | Clean trip boundaries. | Decided (idea); exact rules Proposed |
| EVT-09 | **Trips**: back-to-back days away from home (one empty day allowed) form one trip with each day shown as a part. | The trial found 79 multi-day runs. | "The 2007 holiday" is one thing. | Proposed |
| EVT-10 | **Home** is asked once in setup or suggested from where most photos are taken, and confirmed; it can change over the years. | Needed for EVT-08 and trips. | Trips work. | Proposed |
| EVT-11 | Midnight does not split an event when the break is shorter than the split gap. | A late party is one event. | – | Proposed |
| EVT-12 | Scans and date-only photos: events come from the date plus the folder, roll or album they came in, never from time gaps. | Scans have no time of day. | Old albums become events. | Proposed |
| EVT-13 | Split, merge and rename by hand; the app learns the preferred break length within limits (P-10). | No default fits everyone. | Events improve with use. | Proposed |
| EVT-14 | One *Events* settings card: *New event after a break of*, *Home*, *Trips*, with a preview count and Undo. Separate from the *Stacks* card. | P-09, P-11. | Easy to change. | Proposed |

## 8 Recurring places and holidays

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| PLC-01 | **Recurring places**: a place visited on many different days (a dance hall, a grandparent's house, a holiday home) is recognised and offered as a saved place with a name. | In one tester's library about a quarter of all photos come from one weekly venue. | "Dance hall" is one tap, not a thousand pins. | Decided (idea list) |
| PLC-02 | At a recurring place, each day is its own event ("Dance hall · 14 March 2024"), not one giant event. | Otherwise everything at that place merges. | Clean events. | Proposed |
| PLC-04 | Place names that can mean several places are checked against camera GPS and the rest of the event; doubtful ones become a question. (The trial found 838 US photos given the wrong town of the same name; 3.0 gets a fix now.) | Wrong places would make false trips. | Trustworthy places. | Decided (3.0 fix); 4.0 rule Proposed |
| PLC-03 | **Holidays**: events that fall on a holiday (3.0 already has holiday dates) are titled by it ("Christmas 2019"). | Families remember holidays. | Searchable occasions. | Decided (idea list) |

---

## 9 Revisions are not stacks

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| REV-01 | **An edit is a revision of that photo, never a stack.** This covers edits made in the app *and* an edited copy made by a phone or another program. Stacks are only for like photos. "This is how it should have been since version 1." | An edit is the same photo; a stack is about different photos of one moment. | No confusion between "versions" and "moments". | Decided (Q24) |
| REV-02 | The photo shows its newest version; *Show original* and *Back to original* are always one tap. The original file is never changed (P-01). | People expect to see their edit. | Edits visible, originals safe. | Proposed |
| REV-03 | **iPhone edited copies** (IMG_E1234 beside IMG_1234): in 4.0 the edited copy becomes the newest version of the photo. In 3.0 it is *not* kept in the archive: only the edits it shows are worked out (crop, straighten, turn; looks such as "Vivid" are only noted) and the file is listed as left out, "keep it". | Without the copy, a look like "Vivid" cannot be shown later. | The iPhone edit survives. | Decided. **3.0 now keeps the edited copy** (iPhone and Mylio) as a revision (owner, 24 Dec 2026), so 4.0 only has to show it |
| REV-04 | **Edited copies from other programs** found by 3.0's metadata merge are today a separate photo linked as "edited version". In 4.0 these links become revisions of the original photo. | Same rule as REV-01. | One photo, its versions inside it. | Decided (Q24); the conversion is Proposed |

---

## 10 Samsung and Pixel motion photos

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| MOT-01 | Samsung and Google Pixel "motion photos" hide a short video inside the photo file. 4.0 recognises them, shows them as one photo with a play button (as Live Photos are in 3.0), and plays the clip. | Android users have these by the thousand. | Motion is not lost or hidden. | Decided (idea list) |
| MOT-02 | The file is kept whole. Writing names and tags into the file must not cut the hidden clip off. | P-01. | The clip survives every write. | Decided |
| MOT-04 | Before 4.0 builds on it: a check with **real** Samsung and Pixel files (3.0 so far checked only made-up files, which kept the clip after a tag write). | Real files differ. | No surprises. | Open (3.0 check still to do) |

---

## 11 Home server

A small, quiet computer at home that holds the library, backs it up, and serves the phones. "Own it yourself, not Google Photos."

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| SRV-01 | A turnkey mini PC with **two M.2 drives**: one holds the library, the other holds a fast, versioned backup. | One box, one plug, already safe. | Most failures are fixed from the second drive in minutes. | Decided |
| SRV-02 | **Versioned backup to the second drive** in the restic style: files cut into checked pieces, each kept once, snapshots in time, old snapshots thinned by simple keep rules, and regular checks that every piece can be read. This replaces 3.0's own backup format in 4.0. | A known, tested design, with tools anyone can use to restore. | Faster backups, many past versions, less space. | Decided (2026-12-20) |
| SRV-03 | **Overnight offsite copy** to a place the user picks: Box, Google Drive, Amazon, another NAS, or others, through rclone. | Fire, theft and flood take both drives. | A copy away from home every morning. | Decided |
| SRV-04 | **Encrypted before upload.** The cloud service only ever sees scrambled pieces. The key is the user's; the app prints a recovery sheet and checks it can be read back. | The cloud provider must not see the photos. | Private offsite backup. | Decided |
| SRV-05 | **Append-only where the service offers it** (for example object lock on Amazon S3 and similar services, or a backup server in append-only mode), so a hacker or ransomware on the home network cannot delete old backups. Where the service has no such option (Box, Google Drive), the app says so in plain words. | Ransomware deletes backups first. | Old backups cannot be wiped from home. | Decided |
| SRV-06 | **Restore without the app** stays a promise (3.0 already ships a standalone restore): with the restic-style format, the standard restic tool can restore too. | The backup must outlive the app. | Photos can always be got back. | Proposed |
| SRV-07 | The 3.0 backup safety rules stay: one-way only (nothing flows back into the library from a backup by itself), verified, tested against faults (power cut, full disk, unplugged drive, sleeping computer). | The owner has lost a database to sync before. | Iron-clad backup. | Decided |
| SRV-08 | 3.0 backups stay readable by 4.0 (restore only) until the user has a verified 4.0 backup and chooses to drop them. | No gap in protection during the change. | A safe move from 3.0 to 4.0. | Proposed |

---

## 12 Phone apps (iPhone and Android)

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| PHN-01 | Native iPhone and Android apps, after or with the server. The **phone is a control point**, not just a viewer. | People live on their phones. | The library in your pocket. | Decided |
| PHN-02 | The app sends new photos to the server as originals (HEIC stays HEIC; date, time and place inside). | 3.0's date rules depend on originals. | Same quality as a desktop import. | Decided |
| PHN-03 | **"Moved to server, remove from phone"**: frees phone space only for photos the server has *and* has backed up. It never deletes anything on the server. | Phones fill up. | Space back, nothing lost. | Decided |
| PHN-04 | **Delete on the phone = delete on the server too**, no second delete, but it goes to the server's **delete vault** (Undo, 30 days), following P-06. | One action, one meaning, still recoverable. | No double work, no surprise loss. | Decided (2026-12-21) |
| PHN-05 | **Mass disappearance asks first**: when many photos vanish at once from a phone (new phone, reset, iCloud change), nothing happens on the server until the person answers. | A reset is not a delete. | A new phone never wipes the library. | Decided (2026-12-21) |
| PHN-06 | **Fast browsing like Mylio**: small thumbnails for every photo on the phone (about 0.5-1 GB for 40,000), larger previews for recent, favourite and opened photos, full size on demand. Works offline. The person sets a size limit. | Instant scrolling without the whole library on the phone. | Fast and light. | Decided |
| PHN-07 | **Cached thumbnails and previews are encrypted**, readable only through the app. | A lost phone must not leak the library. | Private cache. | Decided (2026-12-21) |
| PHN-08 | **Prefetch on Wi-Fi and charging**: the phone fills its cache then, not on mobile data. | Saves data and battery. | Ready when needed. | Decided |

---

## 13 Sharing

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| SHR-01 | **Family-only remote access**: family members reach the server from outside the home only after a login at the edge (3.0's plan: Cloudflare Tunnel and Access, so the server opens no ports). | No stranger ever reaches the app. | Safe access from anywhere. | Decided (Spec 3 plan) |
| SHR-02 | For households that cannot set up Cloudflare, a simpler supported route (for example a private network app such as Tailscale), chosen in setup. | A turnkey box must not need a network expert. | Remote access anyone can switch on. | Open |
| SHR-03 | Sharing by album, view only or allowed to add (3.0's plan), now also by event and by person ("everything with the grandkids"), each showing only what was shared. | Family members see chosen photos only. | Fine-grained sharing. | Decided (album); event/person Proposed |
| SHR-04 | **Single-photo links**: a long random link to one photo (or a small set), with an end date, that can be switched off at any time. It shows a display version, never the original, and no other photo. | Sending one photo to someone outside the family. | Easy sharing without an account. | Decided (idea); details Proposed |

---

## 13a TV displays (added 25 December 2026)

From the owner's ideas file "finding photos and backup ideas" (updated 25 December 2026). Feature IDs TV-01 to TV-12.

**What it is:** any TV in the house becomes a display of the library. The operator assigns a TV an album, event, person or saved search, and the server keeps it playing. Five TVs or ten is the same code: one playback loop per TV.

**Why it is cheap to run:** the server never streams video. For each slide it gives the TV the web address of a TV-sized JPEG, and the TV fetches it. Ten TVs changing photo every 10 seconds is about one small image a second.

| Part | What | Why | Outcome |
|---|---|---|---|
| Finding TVs (TV-01) | DLNA TVs by SSDP, Chromecast and Google TV by mDNS | Nobody types an address | TVs appear by their own names |
| Displays table (TV-02) | Name, room, protocol, address, screen size, what it can do, last seen | TVs come and go, change address and get renamed | A stable list that survives restarts |
| Drivers (TV-03, TV-04) | One small driver per kind of TV behind show / stop / status; DLNA first, then Google Cast | Each brand speaks differently | A new kind of TV is one new driver |
| Display page (TV-05) | A full-screen page at /display/<id> for any TV browser, Fire TV stick, old tablet or Raspberry Pi | Some TVs' DLNA cannot show photos | No TV is left out |
| Assignments (TV-06) | Display, source (album, event, person, saved search), order (date or shuffle), seconds per photo, optional on/off times | The core ask | Each TV plays its own collection on its own schedule |
| Playback (TV-07) | One background loop per TV: next photo, retry when the TV drops, carry on where it stopped | TVs sleep, lose Wi-Fi, switch to Netflix | Displays recover by themselves |
| TV-sized images (TV-08) | JPEG sized to the display (1080p or 4K), cached, never the original | TVs cannot show HEIC and choke on big files | Fast, reliable slides |
| Displays screen (TV-09) | Desktop and phone: every TV, online or not, what it shows; assign, play, pause, next, stop; a test button | One place for every screen | Full control from anywhere in the house |
| Privacy (TV-11) | Only what is marked shareable can be assigned to a TV | A TV is seen by visitors | Private photos never reach a TV |
| TV browses (TV-12) | Also a read-only DLNA media server, so a TV can browse shared albums from its own menu | Some people prefer the TV remote | An extra to push, cheap once the server exists |

**Build order:** 1. one TV by DLNA push (proves the owner's brands show photos); 2. many TVs (assignments, playback, Displays screen); 3. Google Cast and the display page; 4. polish: on/off times, transitions, AirPlay if worth it (TV-10), and TV-12.

**Known limits:** brands differ (some TVs play only video or music over DLNA; the display page is the fallback, and the test button records what works); some TVs, Samsung especially, ask once on screen to allow the device; a switched-off TV cannot be woken over DLNA (Cast and the display page come back by themselves); everything works on the home network only, so another property needs its own server.

**Open for the owner:** which TV brands and models are in the house; may a playlist mix photos and short videos (Live Photos), or stills only.

---

## 14 A library for someone else, and handing it over

A family member's large library (~90,000 photos) will be set up and processed as a **separate library** on the owner's computer, then handed over to her to keep on her own machine. The same path must make getting started easy for any new person.

### 14.1 Setting up and processing

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| LIB-01 | **New library for someone else**: a short guided setup asks for the new owner's name, where her archive will live (ideally a disk that will go to her), and where her backup goes. It never touches the helper's own library. | Two libraries must never mix. | Clean separation from the first minute. | Proposed |
| LIB-02 | The window title and a coloured band always say **whose library is open**. Switching libraries is a menu item, not a restart. | Working on two libraries invites mistakes. | Nobody files photos into the wrong library. | Proposed |
| LIB-03 | The new owner is the library's main person (operator) from the start; the helper works *for* her. Every change is recorded with who made it, as in 3.0's change log. | The library is hers. | She can see what was done for her. | Proposed |
| LIB-04 | The helper may run imports, dates, places, stacks and **culling suggestions**, but **accepting rejects and deleting are left to the new owner** unless she asks the helper to do it. | Her photos, her choices. | Nothing of hers is deleted by someone else by default. | Proposed |
| LIB-05 | Heavy work runs overnight in the background (3.0's import speeds and schedules); progress says "about 3 nights left". | 90,000 photos take time. | Calm, predictable processing. | Proposed |
| LIB-06 | What the app learns while the helper works (likeness, culling levels) is kept with the library and listed; at hand-over she can keep it or go *Back to the standard rules*. | The helper's habits are not hers. | Her library learns her taste. | Proposed |

### 14.2 Handing over

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| LIB-07 | **A portable library** is the database, the archive disk(s), the delete vault, and the backup. 3.0 already finds files by "disk + place on that disk" and keeps each computer's disk locations separately, so a library can move to a new computer. | Moving must not break links. | The library opens on her computer. | Decided (3.0 design); hand-over screens Proposed |
| LIB-08 | **Prepare for hand-over**: one button checks everything (all files present and readable, a fresh verified backup, nothing waiting to be written into files, no job half-done), and lists anything the new owner must decide (waiting photos, suggested rejects, possible events). | A clean start for her. | No loose ends handed over. | Proposed |
| LIB-09 | **Open a library someone gave you**: on her computer, the app finds the disks by their labels, asks her to confirm, and opens the library as hers. She becomes the operator; the helper's access ends. | It must work for a non-expert. | Two or three clicks. | Proposed |
| LIB-10 | **Backup after hand-over**: her backup continues on her own target. The helper's copies of her library (working copies and backups) are deleted only after she confirms her own backup is complete and verified. | Privacy, without a gap in safety. | One safe owner, no leftover copies. | Proposed |

### 14.3 Getting started easily (any new person)

| ID | What | Why | Outcome | Status |
|---|---|---|---|---|
| LIB-12 | A **Start here** page with three steps (where your photos are; where the archive goes; where the backup goes), each one big button, with progress and plain words. | First impressions decide if people stay. | A working library on day one. | Proposed |
| LIB-13 | A one-page printable guide, and a short "What the app did for you" summary after the first import (photos found, dates fixed, stacks, events, things to decide). | People of 70 like paper and a clear summary. | Confidence. | Proposed |

---

## 15 Models and licences

Full table with sources: the review, section 4 (checked 23 December 2026). To re-check before each model is shipped.

| Use | Allowed (bundle or download) | Avoid |
|---|---|---|
| Sentence search | **SigLIP 2** (Apache 2.0); OpenCLIP with LAION weights (MIT; with care) | Apple MobileCLIP / MobileCLIP2 weights (research-only terms) |
| Faces found | **YuNet** (MIT; already shipped in 3.0) | dlib 68-point landmarks (no commercial use) |
| Faces matched | **SFace** (Apache 2.0; risk: training data may have been research-only, to be confirmed) | — |
| Eyes and smiles | **MediaPipe Face Landmarker** (Apache 2.0; partly confirmed) | — |
| Quality / taste | No learned quality model in the first version; sharpness, exposure and faces need no model. LAION aesthetic predictor (Apache 2.0, nearly confirmed) only later, ranking only | pyiqa / TOPIQ (non-commercial); CLIP-IQA (non-commercial); MUSIQ, NIMA and OpenCV BRISQUE weights (terms not confirmed) |
| Text in photos | RapidOCR as an optional download (licence to check) | — |
| Voice (Linux option) | whisper.cpp and its models (MIT); faster-whisper (MIT); Whisper (MIT) | Electron's built-in speech (sends audio to Google) |
| Backup and offsite | restic (BSD 2-clause), Kopia (Apache 2.0), rclone (MIT): licences to re-confirm | — |

Every shipped model comes with a third-party notices file. Apple's patents on HEVC and the Sea-thru method remain separate legal checks (Stack decisions, licensing notes). Models are downloaded on first use where they are large (as 3.0 does for its depth model).

---

## 16 3.0 spec rules that 4.0 replaces

(Also R-15: 3.0's 2/10/60 s similar-photo choices → STK-14 settings; R-16: this draft's first "same day and same place" events → EVT-06 to EVT-10.)

"Spec 3" is *PyPhotoOrganizer Spec 3 - Spec and rules* (line numbers from `pandoc -t plain`). Code paths are under `v2/`. 3.0 itself ships unchanged.

| # | 3.0 rule | Replaced in 4.0 by | Source |
|---|---|---|---|
| R-01 | "No AI culling module … anyone who wants eyes, smiles and focus judged by AI uses a dedicated culling tool"; "simple stack review with no AI culling" listed as settled | Culling inside stacks (section 3) | Spec 3 › Similar photos (line ~3940); Spec 3 › Open decisions (line ~4381) |
| R-02 | Suggested pick = "the sharpest, a plain calculation with no AI"; `pick_photo_id` "suggestion only, never chosen for the operator" | Ranked cover; a cover the person chose is kept (CULL-09) | Spec 3 › Similar photos; `core/db/schema.sql:656`; `core/similar/_find.py:232` |
| R-03 | "Similar photos are never settled together"; Spec 7: "never settled in bulk" | Accept all suggested rejects per stack, selection, filter or whole library, with warnings (CULL-14/15) | Spec 3 › Settling duplicates together (line ~4159); Spec 7 line 291 |
| R-04 | "Comparing before choosing (required)" for every choice | Still required for choices a person makes in compare; not required for accepting the app's suggested rejects, which are shown dimmed with reasons | Spec 3 › Comparing before choosing (line ~4036) |
| R-05 | The stack is a small corner badge; the badge opens compare | Fanned card edges; badges only edit their value (STK-02/03) | Spec 7 line 128; `screens/src/similar/StackBadge.tsx` |
| R-06 | A stack is a to-do item: open, settled or kept_all; only open stacks are flagged | Stacks last (STK-08) | `core/db/schema.sql:657`; `core/similar/_groups.py:62-73` |
| R-07 | Similar photos = shots within 2, 10 or 60 seconds plus look-alike | Likeness from place, day, time tightness and look-alike, adjustable and learned (STK-09 to 11) | Spec 3 › Similar photos (line ~4153); `schema.sql` DatabaseMetadata `similar_time_window` |
| R-08 | A search always replaces the view and searches everything | Search in the current window first, *Search everywhere* one click (SRCH-05) | `screens/src/.../PhotoReview.tsx:472-480` (review C11) |
| R-09 | Merge "keep both, linked as original and edited version"; similar decision `linked_edit` | An edited copy is a revision of the photo (REV-01, REV-04) | Spec 3 › metadata merge (line ~3984); `core/merge/_apply.py:214`; `schema.sql:250-256, 667` |
| R-10 | iPhone edited copy IMG_E is not a photo of its own, only an edit record | It becomes the photo's newest version (REV-03) | `core/imports/_scan.py:5-12`; CC-058 |
| R-11 | People = whose photos are whose, no faces | People also = who is in the photos (FACE-04) | `core/db/schema.sql:105-114`; CC-004 item 1 |
| R-12 | Phones and tablets: "the same web screens in a smaller layout … not a second app"; every decision made later on the desktop | Native phone apps; the phone is a control point (section 12) | Spec 3 › Planned for version 3 (line ~4432) |
| R-13 | Phone import through a third-party sync app into the import folder | The 4.0 phone app sends originals itself (PHN-02); the sync-app route stays for people without the app | Stack decisions SD-14 |
| R-14 | 3.0's own backup (content-addressed objects, snapshots, standalone restore) | Restic-style versioned backup, offsite through rclone, encrypted, append-only where offered (section 11) | CC-030, D-45 (`v2/CONTRACT_CHANGES.md:892`) |

---

## 17 Open questions for the owner

**Decisions still open**

1. **Build order.** Still open. After stacks (and events): sentence search first, or culling first? (They do not depend on each other when running; this is only which is built first. Review Q30.)
2. **Stack and event starting values**: the trial proposes 2 min / alike 14 / 1 km GPS safety / 10 min longest stack, and a 4 h event break. Agree as starting values, to be retested on the other libraries? Which event break in 2-6 h: 3, 4 or 5 h?
3. **How specs are kept** (Q31): **Decided 24 Dec 2026: Markdown in the repository is the master; Word and PDF are no longer used.**

**From the review, not yet answered**

4. Review questions Q1-Q8 and Q29 (look of an open stack, the grid key that opens a stack, a separate *Show stacks* switch, whether a stack outlives its choices, one tile per stack in results, chips from the sentence, where the model runs, offline search on phones), and approval of the model list in section 15 (no learned quality model at first). Recommended answers are in the review.

**New in this draft**

5. ~~iPhone edited copies in 3.0~~ **Answered 24 Dec 2026**: 3.0 keeps them (and Mylio's) as revisions now.
6. Should favourites ever be *suggested* as rejects (shown dimmed), or never suggested at all? (Q20 settled bulk accept only.)
7. Remote access for households without Cloudflare: Tailscale or another route? (SHR-02)
8. Backup engine: restic itself, or Kopia, or our own restic-style code? (SRV-02)
9. Hand-over: should the helper ever accept rejects or delete in someone else's library, and only with her written OK? (LIB-04)
10. ~~Start the family member's library in 3.0?~~ **Answered 24 Dec 2026**: yes, after the 3.0 edited-copy fix, as its own library (LIB-11).
11. **When to start 4.0**: the full design phase (screens, schema, tests) can start now on paper; building should wait until 3.0 has passed its restarted testing, so fixes to 3.0 do not have to be made twice.
12. **Home and long stays** (EVT-08, EVT-10): ask for home in setup, or suggest it from the photos and confirm? What counts as a long stay elsewhere (overnight, or 2+ days)?

## Owner answers, 24 December 2026

These win over anything above. Stacks and events are separate topics with separate rules.

**Stacks (look-alike photos)**
- Starting values: photos within **2 minutes** of each other and within **100 m** (when both have GPS), from **all cameras and phones together**. The camera or phone is never a stacking rule: many people shoot the same moment on different or shared phones.
- Keys: **Down arrow opens** a stack, **Up arrow closes** it. (Since CC-097 the 3.0 large view uses only Left/Right for previous/next; Up/Down do nothing there, kept for this.)

**Events (what you were doing)**
- Starting values: a new event after a **4-hour** break, or when photos are more than **1 km** apart without a trip connecting them.
- **Locations, not "home".** A library can have several regular locations, each named by the person (for example "Home 1", "Home 2", or a street name). The app never assumes one home.

**Places**
- The app never makes a place real without a person's approval, except the photo's own camera GPS. Everything else is a suggestion in review. A "No place yet" list lets the person decide whether they care.

**Order of work**
- There is **no defined order** between sentence search and culling. Plans and wording must not imply one until the owner sets it.

**Tasks for when 4.0 development starts**
- Review the backup engine again (restic recommended); 4.0 may change what 3.0 does.
- Revisit the remote access route (Tailscale suggested).
- Review all UX details with the owner before development starts (open-stack look, stack lasting after a choice, one tile per stack, and the rest from the review).
- Revisit speed targets and learned measures in 4.0's first testing.

**Someone else's library**
- A helper may confirm rejects or delete only with the owner's OK; the library's owners or a super user may, always with a double confirmation.

**Settings, never fixed values (owner, 24 December 2026).** Every time and distance used for stacks and for events is a setting the person can change; the values above are only starting values. Stacks: time apart (start 2 minutes), place apart (start 100 m). Events: break that starts a new event (start 4 hours), distance that starts a new event (start 1 km). No such value is hard-coded.
