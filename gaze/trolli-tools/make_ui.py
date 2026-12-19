#!/usr/bin/env python3
"""Draws the Trolli Tools menu pictures (mode-0..3.png, one per mode value, plus the tab icon) with Pillow.

Mode value: bit 0 gaze, bit 1 touch; 0 is the hand laser.

  python3 make_ui.py <out dir> [font.ttf]

The layout is shared with trolli-tools.cpp: a W x H picture with three mode buttons in one row across the
vertical middle (BAND_Y0..BAND_Y1), so a click maps to a button by x alone, whichever way SteamVR counts y.
"""
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 600
MARGIN, GAP = 60, 40
BW = (W - 2 * MARGIN - 2 * GAP) // 3
BAND_Y0, BAND_Y1 = 170, 430
MODES = [("hand", "Hand laser", "Point and pinch"),
         ("gaze", "Gaze select", "Look and pinch"),
         ("touch", "Touch", "Poke the panels")]
# Colour tokens from the Trolli Tools style sheet (docs/STYLE.md, section 1); keep in sync with recorder/handrec/theme.py.
LINE = (70, 75, 88)
BG, CARD, ACCENT, TEXT, DIM, INK = (22, 24, 30), (46, 50, 60), (255, 153, 51), (242, 243, 246), (160, 165, 178), (22, 24, 30)


def font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def draw(mode, out, fpath, fbold):
    im = Image.new("RGBA", (W, H), BG + (255,))
    d = ImageDraw.Draw(im)
    d.text((MARGIN, 50), "Trolli Tools", font=font(fbold, 52), fill=TEXT)
    d.text((W - MARGIN, 72), "input mode", font=font(fpath, 30), fill=DIM, anchor="ra")
    for i, (key, title, sub) in enumerate(MODES):
        x0 = MARGIN + i * (BW + GAP)
        on = mode == 0 if key == "hand" else bool(mode & (1 if key == "gaze" else 2))
        d.rounded_rectangle((x0, BAND_Y0, x0 + BW, BAND_Y1), 16, fill=ACCENT if on else CARD,
                            outline=None if on else LINE, width=3)
        col = INK if on else TEXT
        d.text((x0 + BW / 2, (BAND_Y0 + BAND_Y1) / 2 - 22), title, font=font(fbold, 46), fill=col, anchor="mm")
        d.text((x0 + BW / 2, (BAND_Y0 + BAND_Y1) / 2 + 36), sub, font=font(fpath, 28),
               fill=INK if on else DIM, anchor="mm")
        if on:
            d.text((x0 + BW / 2, BAND_Y1 - 30), "ON", font=font(fbold, 26), fill=INK, anchor="mm")
    d.text((MARGIN, H - 110), "Gaze and Touch can be on together. Double blink turns Gaze on or off.",
           font=font(fpath, 28), fill=DIM)
    d.text((MARGIN, H - 68), "In Gaze select, a middle pinch nudges the cursor and teaches the calibration.",
           font=font(fpath, 28), fill=DIM)
    im.save(out)


def icon(out, fbold):
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, 248, 248), 56, fill=ACCENT)
    d.text((128, 132), "TT", font=font(fbold, 120), fill=INK, anchor="mm")
    im.save(out)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):   # never an output folder named after a flag
        sys.exit("usage: make_ui.py OUTDIR [FONT.otf]")
    out = sys.argv[1]
    fpath = sys.argv[2] if len(sys.argv) > 2 else "/usr/share/fonts/opentype/inter/Inter-Regular.otf"
    fbold = fpath.replace("Regular", "SemiBold")  # style sheet: SemiBold
    for mode in range(4):
        draw(mode, f"{out}/mode-{mode}.png", fpath, fbold)
    icon(f"{out}/icon.png", fbold)
