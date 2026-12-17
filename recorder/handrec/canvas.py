"""Pictures for the headset without Pillow: an RGB canvas, rectangles with rounded corners, pre-drawn glyphs and pose
pictures (raw RGB from make_assets.py), and a PNG writer. All copying is whole rows of bytes, so a full menu takes a
few tens of milliseconds on the Frame."""
import json
import math
import os
import struct
import zlib


try:
    from lang import tr, mark as _mark     # recorder/lang.py (on sys.path in the app, the kit and the tests)
except ImportError:                         # pragma: no cover - canvas on its own
    def tr(s):
        return s

    def _mark(lines, code=None):
        pass


class Font:
    """One text style: a strip of opaque glyph cells (raw RGB) and their widths."""

    def __init__(self, folder, name):
        meta = json.load(open(os.path.join(folder, name + ".json")))
        self.name, self.h, self.w = name, meta["height"], meta["width"]
        self.bg = tuple(meta["bg"])
        self.glyphs = {ch: tuple(v) for ch, v in meta["glyphs"].items()}   # char -> (x in strip, width)
        self.strip = open(os.path.join(folder, name + ".rgb"), "rb").read()
        if len(self.strip) != self.w * self.h * 3:
            raise ValueError(f"{name}: strip size does not match")

    def width(self, text):
        """Width of English text as the person sees it (translated, like Canvas.text draws it)."""
        return self._width(tr(text))

    def _width(self, text):
        return sum(self.glyphs.get(c, self.glyphs["?"])[1] for c in text)

    def wrap(self, text, max_w):
        """English text, translated, then broken into lines of at most max_w pixels (the lines are drawn as they are:
        drawing a translated line again leaves it unchanged)."""
        lines = self._wrap(tr(text), max_w)
        _mark(lines)
        return lines

    def _wrap(self, text, max_w):
        """Lines of at most max_w pixels, broken at spaces (a word longer than a line gets its own line)."""
        lines, cur = [], ""
        for word in text.split():
            t = word if not cur else cur + " " + word
            if self._width(t) <= max_w or not cur:
                cur = t
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        return lines


class Image:
    """A raw RGB picture from make_assets.py (pose pictures, icons)."""

    def __init__(self, path):
        with open(path, "rb") as f:
            w, h = struct.unpack("<II", f.read(8))
            self.w, self.h, self.data = w, h, f.read()
        if len(self.data) != w * h * 3:
            raise ValueError(f"{path}: size does not match")

    @staticmethod
    def from_gray(w, h, gray, tw, th, flip=False):
        """A tw x th RGB picture from a camera's gray frame (nearest pixel); flip = turned 180 degrees."""
        out = Image.__new__(Image)
        out.w, out.h = tw, th
        xs = [min(w - 1, x * w // tw) for x in range(tw)]
        rows = []
        for y in range(th):
            sy = min(h - 1, y * h // th) * w
            row = bytes(gray[sy + sx] for sx in xs)
            if flip:
                row = row[::-1]
            rows.append(bytes(b for v in row for b in (v, v, v)))
        out.data = b"".join(rows[::-1] if flip else rows)
        return out

    def scaled(self, size):
        """A size x size copy (nearest pixel): pose thumbnails on the card."""
        out = Image.__new__(Image)
        out.w = out.h = size
        rows = []
        xs = [min(self.w - 1, x * self.w // size) for x in range(size)]
        for y in range(size):
            sy = min(self.h - 1, y * self.h // size) * self.w
            row = bytearray(size * 3)
            for k, sx in enumerate(xs):
                o = (sy + sx) * 3
                row[k * 3:k * 3 + 3] = self.data[o:o + 3]
            rows.append(bytes(row))
        out.data = b"".join(rows)
        return out


def _corner_alpha(r):
    """Alpha rows for a rounded corner of radius r (top-left), anti-aliased: row y -> bytes of r values."""
    out = []
    for y in range(r):
        line = bytearray()
        for x in range(r):
            d = ((r - x - 0.5) ** 2 + (r - y - 0.5) ** 2) ** 0.5
            line.append(max(0, min(255, int(round((r - d + 0.5) * 255)))))
        out.append(bytes(line))
    return out


class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.px = bytearray(bytes(bg) * (w * h))

    def rect(self, x, y, w, h, color, radius=0):
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(self.w, int(x + w)), min(self.h, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return
        r = min(int(radius), (x1 - x0) // 2, (y1 - y0) // 2)
        c = bytes(color)
        for yy in range(y0, y1):
            inset = 0
            if r:
                d = min(yy - y0, y1 - 1 - yy)
                if d < r:
                    dy = r - d - 0.5
                    inset = int(round(r - math.sqrt(max(r * r - dy * dy, 0.0))))
            a, b = x0 + inset, x1 - inset
            if b > a:
                o = (yy * self.w + a) * 3
                self.px[o:o + (b - a) * 3] = c * (b - a)

    def image(self, img, x, y):
        for yy in range(img.h):
            ty = y + yy
            if 0 <= ty < self.h:
                n = min(img.w, self.w - x)
                o = (ty * self.w + x) * 3
                self.px[o:o + n * 3] = img.data[yy * img.w * 3:(yy * img.w + n) * 3]

    def text(self, font, x, y, s, anchor="l", max_w=None):
        """Draws s with its top at y. anchor l/c/r = x is the left edge, the centre or the right edge. Text wider
        than max_w is cut with an ellipsis. s is English; the person sees it in the app's language (lang.tr)."""
        return self._text(font, x, y, tr(s), anchor, max_w)

    def _text(self, font, x, y, s, anchor="l", max_w=None):
        if max_w is not None and font._width(s) > max_w:
            while s and font._width(s + "…") > max_w:
                s = s[:-1]
            s = s.rstrip() + "…"
        tw = font._width(s)
        x = int(x - tw // 2 if anchor == "c" else x - tw if anchor == "r" else x)
        for ch in s:
            gx, gw = font.glyphs.get(ch, font.glyphs["?"])
            n = min(gw, self.w - x)
            if x >= 0 and n > 0:
                for row in range(font.h):
                    ty = y + row
                    if 0 <= ty < self.h:
                        o = (ty * self.w + x) * 3
                        so = (row * font.w + gx) * 3
                        self.px[o:o + n * 3] = font.strip[so:so + n * 3]
            x += gw
        return tw

    def paragraph(self, font, x, y, s, max_w, gap=1.3, anchor="l"):
        """Wrapped text; returns the y below the last line."""
        for line in font._wrap(tr(s), max_w):     # translated whole, then wrapped
            self._text(font, x, y, line, anchor=anchor)
            y += int(font.h * gap)
        return y

    def png(self, path, level=1, radius=0):
        """radius > 0: rounded corners, transparent outside (RGBA PNG; Trolli asked for rounded card edges)."""
        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
        row = self.w * 3
        if radius > 0:
            return self._png_rgba(path, level, int(radius), chunk)
        raw = b"".join(b"\x00" + bytes(self.px[y * row:(y + 1) * row]) for y in range(self.h))
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)) +
                    chunk(b"IDAT", zlib.compress(raw, level)) + chunk(b"IEND", b""))
        os.replace(tmp, path)
        return path

    def _png_rgba(self, path, level, r, chunk):
        rows, row = [], self.w * 3
        corner = _corner_alpha(r)
        for y in range(self.h):
            a = bytearray(b"\xff" * self.w)
            cy = y if y < r else (self.h - 1 - y if y >= self.h - r else None)
            if cy is not None:
                c = corner[cy]
                a[0:r] = c
                a[self.w - r:] = c[::-1]
            rgb = self.px[y * row:(y + 1) * row]
            px = bytearray(self.w * 4)
            px[0::4], px[1::4], px[2::4], px[3::4] = rgb[0::3], rgb[1::3], rgb[2::3], a
            rows.append(b"\x00" + bytes(px))
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 6, 0, 0, 0)) +
                    chunk(b"IDAT", zlib.compress(b"".join(rows), level)) + chunk(b"IEND", b""))
        os.replace(tmp, path)
        return path

    def rgba(self, path, radius=0):
        """Raw picture for the panel's GL path: uint32 w, h (little-endian) + RGBA rows, top row first. Rounded
        corners are transparent when radius > 0."""
        r, row = int(radius), self.w * 3
        corner = _corner_alpha(r) if r > 0 else []
        out = bytearray(struct.pack("<II", self.w, self.h))
        full = b"\xff" * self.w
        for y in range(self.h):
            a = bytearray(full)
            cy = (y if y < r else (self.h - 1 - y if y >= self.h - r else None)) if r > 0 else None
            if cy is not None:
                a[0:r] = corner[cy]
                a[self.w - r:] = corner[cy][::-1]
            rgb = self.px[y * row:(y + 1) * row]
            px = bytearray(self.w * 4)
            px[0::4], px[1::4], px[2::4], px[3::4] = rgb[0::3], rgb[1::3], rgb[2::3], a
            out += px
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(out)
        os.replace(tmp, path)
        return path
