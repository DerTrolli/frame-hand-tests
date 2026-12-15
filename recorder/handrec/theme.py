"""Colours, text styles and sizes shared by make_assets.py (draws the font atlases with Pillow on a PC) and the app on
the headset (which only copies pre-drawn glyphs: no Pillow, no numpy there). Change a style here, then rebuild the kit."""

BG = (22, 24, 30)
PANEL = (34, 37, 45)
CARD = (46, 50, 60)
LINE = (70, 75, 88)
TEXT = (242, 243, 246)
DIM = (160, 165, 178)
ACCENT = (255, 153, 51)
GREEN = (62, 168, 104)
RED = (214, 64, 64)
INK = (22, 24, 30)
BLUE = (64, 140, 230)           # the left hand's dot (the right hand's is ACCENT)

MENU_W, MENU_H = 1280, 800      # dashboard tab, 2.0 m wide
CARD_W, CARD_H = 1120, 600      # floating card while recording, 1.0 m wide
PICTURE = 420                   # pose pictures are PICTURE x PICTURE

FONT_REGULAR = "Inter-Regular"
FONT_BOLD = "Inter-SemiBold"

# name: (font, pixel size, foreground, background). Glyphs are opaque, so every background a text sits on needs a style.
STYLES = {
    "title": (FONT_BOLD, 52, TEXT, BG),
    "h2": (FONT_BOLD, 34, TEXT, BG),
    "body": (FONT_REGULAR, 28, TEXT, BG),
    "dim": (FONT_REGULAR, 24, DIM, BG),
    "btn": (FONT_BOLD, 30, TEXT, CARD),
    "btn_sub": (FONT_REGULAR, 22, DIM, CARD),
    "btn_on": (FONT_BOLD, 30, INK, ACCENT),
    "btn_on_sub": (FONT_REGULAR, 22, INK, ACCENT),
    "btn_done": (FONT_BOLD, 30, TEXT, GREEN),
    "btn_done_sub": (FONT_REGULAR, 22, TEXT, GREEN),
    "btn_red": (FONT_BOLD, 30, TEXT, RED),
    "btn_red_sub": (FONT_REGULAR, 22, TEXT, RED),
    "card_meta": (FONT_REGULAR, 26, DIM, BG),
    "card_head": (FONT_BOLD, 44, TEXT, BG),
    "card_text": (FONT_REGULAR, 34, TEXT, BG),
    "card_small": (FONT_REGULAR, 24, TEXT, BG),       # long spoken texts (setup, brief) on the card
    "bar_wait": (FONT_BOLD, 40, TEXT, CARD),
    "bar_count": (FONT_BOLD, 40, INK, ACCENT),
    "bar_rec": (FONT_BOLD, 40, TEXT, RED),
    "bar_ok": (FONT_BOLD, 40, TEXT, GREEN),
    "pic": (FONT_REGULAR, 24, DIM, PANEL),
    "dot_l": (FONT_BOLD, 30, TEXT, BLUE),
    "dot_r": (FONT_BOLD, 30, INK, ACCENT),
    "clock_rec": (FONT_REGULAR, 28, TEXT, RED),
    "clock_wait": (FONT_REGULAR, 28, DIM, CARD),
    "clock_count": (FONT_REGULAR, 28, INK, ACCENT),
    "clock_ok": (FONT_REGULAR, 28, TEXT, GREEN),
}
CHARS = "".join(chr(c) for c in range(32, 127)) + "·–—…°✓×"
