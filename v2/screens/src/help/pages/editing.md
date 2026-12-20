Edits never change your original file. They are kept with the photo, and you can remove any of them later.

## The Edit view

Select a photo and press `E` (or right-click it and choose **Edit**). The side panel has:

- **Quick Fix** and **Auto Enhance**, one click each. Each is on a photo once: pressed again, it changes nothing (its × under What you changed takes it off).
- Crop, turn, red-eye, and straighten (with **Straighten for me**).
- **Crop for me** (`Shift+C`), under Straighten for me.
- Brightness, contrast and saturation sliders.

The picture changes as you move a slider; letting go saves the change. There is no Save button. Every change is listed with its own remove button, and **Back to the original** removes them all (Undo brings them back). Beside the photo's name, **Edited** or **Not edited** says whether the photo has changes; it follows every change, Undo, Redo and **Back to the original**. **Show:** at the top right chooses what to look at: **With changes**, **Original** or **Side by side**. A photo with no changes says **No changes yet** there; Original and Side by side still work and say the picture is the same. The arrows, or the `←` and `→` keys, go to the next selected photo; `Esc` closes.

## Cropping by hand

Press **Crop** (or `C`). Drag a corner, or the bar in the middle of a side to move only that side; drag inside the box to move it. With a fixed shape (Square, 4 : 3 …) a side keeps the shape by growing or shrinking the other way about the middle. While you drag a corner or a side, a round loupe shows the picture under the pointer magnified, with the crop line and a cross on the exact point; it sits on the far side of the picture from the pointer and goes away when you let go.

For fine work, zoom in with the zoom button, `Ctrl +` or `Ctrl` and the mouse wheel; the wheel scrolls, and holding `Space` while you drag moves the zoomed photo (so does dragging with the middle mouse button, or dragging outside the crop box). At Fit there is nothing to move: zoom in first. While you drag a corner or side, a magnifier sits right on the pointer, its cross on the exact point. The arrow keys move the corner, side or box you grabbed last by one screen dot, ten with `Shift`. The arrows by **Suggestion 1 of 3** and `↑` `↓` step through Crop for me's suggestions until you grab the box.

## Crop for me

Press **Crop for me** (or `Shift+C`). It looks for a print in the photo: a photo of an old print lying on a desk, a table, carpet or a scanner. While it looks, which takes about half a second, the button and the picture say "Looking for the print…". Then the crop tool opens with a suggested crop over the photo, and the reason in plain words, for example "Finds the print and squares it" or "Puts the two faces on the upper third". When there are several, step through them with the arrows by **Suggestion 1 of 3** (or the `↑` and `↓` keys), or click one.

When it finds a print, a thin bright line with a dot at each corner shows the edges it found, and the crop box sits inside that line. A note says what it cannot do yet, for example "This print is photographed at an angle; a perspective fix is not available yet" (shown next to the line) or that several prints were found and only the largest is suggested.

When it finds nothing, it says so plainly, for example "No print with clear edges was found.", and the crop tool stays open on the whole photo so you can crop by hand.

- You can still drag the box, its corners or its sides before you accept.
- A shape button (Free, As taken, Square, 4 : 3 …) asks again for a crop in that shape.
- **Crop** (`Enter`) saves the crop shown. When a print was found, it is also turned square first. **Cancel** (`Esc`) changes nothing.
- When the photo is cropped to another shape, such as Square, and you straighten it by hand, a line under the slider offers the largest crop of that shape with no empty corners. **Show it** opens it in the crop tool.

## The underwater fix

Underwater photos lose their reds with depth. Select the photos of a dive and press `U` (or right-click one and choose **Underwater fix**, or use **Underwater fix** on the bar below the grid). Each photo is measured on its own and fixed; it is one step, with one Undo.

- The first time, a helper file of about 100 MB, which works out how far away things are, is downloaded, with a progress bar.
- **Whole dive** works on every photo of the dive; its sliders change all of them except the ones you touched up by hand.
- **This photo** gives every slider for one photo, with a live picture.

## Turns in the files

Turns and straightening are kept with the photo. With **Write changes into files** on, a turn is also written into the file (a JPEG and most others), so other apps show it turned.

Straightening is kept in this app only. Your photo file is not changed, so you can undo it at any time. Other programs (Google Photos, Windows, a phone) will still show the photo as it was. When you export the photo, the straightened picture is drawn into the copy; the corners are cut a little to keep it rectangular. The first time you straighten, the edit view says this; the **?** beside Straighten shows it again.

**Export** always writes photos upright, with turns, straightening and other edits drawn into the exported copy only. **Apply rotations** (Utilities, **Advanced**) draws them into your photos themselves, as a new copy of each; most people never need it. See [Backups and Utilities](#utilities).

A HEIC photo (most iPhone photos) is different: other apps show it by a turn stored inside the file that this app cannot change. A turn you give a HEIC photo shows in this app and in every copy you export, but another app opening the original file will not see it.
