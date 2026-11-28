"""Draws the Now-playing buttons: each icon on a quiet circle (nf_*.png) and
on the own.audio violet (f_*.png, focused). Run with Pillow; the PNGs are
committed, Kodi never runs this."""
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(__file__), "..", "plugin.audio.ownaudio", "resources", "skins", "Default", "media")
S = 4  # draw big, scale down for smooth edges
SIZE = 120
VIOLET = (110, 68, 255, 255)
QUIET = (255, 255, 255, 34)
WHITE = (255, 255, 255, 255)
FONT = sys.argv[1] if len(sys.argv) > 1 else None


def canvas(bg):
    im = Image.new("RGBA", (SIZE * S, SIZE * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, SIZE * S - 1, SIZE * S - 1), fill=bg)
    return im, d


def p(x, y):
    return (x * S, y * S)


def play(d):
    d.polygon([p(48, 36), p(48, 84), p(86, 60)], fill=WHITE)


def pause(d):
    d.rectangle([p(44, 38), p(55, 82)], fill=WHITE)
    d.rectangle([p(65, 38), p(76, 82)], fill=WHITE)


def prev(d):
    d.rectangle([p(38, 40), p(45, 80)], fill=WHITE)
    d.polygon([p(82, 40), p(82, 80), p(48, 60)], fill=WHITE)


def nxt(d):
    d.rectangle([p(75, 40), p(82, 80)], fill=WHITE)
    d.polygon([p(38, 40), p(38, 80), p(72, 60)], fill=WHITE)


def skip(d, secs, forward):
    """A circle open at the top, its arrowhead pointing the way time moves:
    right for forward, left for back."""
    d.arc([p(30, 30), p(90, 90)], start=-60, end=240, fill=WHITE, width=6 * S)
    if forward:  # the arc's top-left end, heading right
        x, y = 60 + 30 * math.cos(math.radians(240)), 60 + 30 * math.sin(math.radians(240))
        d.polygon([p(x - 2, y - 10), p(x - 2, y + 10), p(x + 14, y)], fill=WHITE)
    else:  # the top-right end, heading left
        x, y = 60 + 30 * math.cos(math.radians(300)), 60 + 30 * math.sin(math.radians(300))
        d.polygon([p(x + 2, y - 10), p(x + 2, y + 10), p(x - 14, y)], fill=WHITE)
    font = ImageFont.truetype(FONT, 26 * S) if FONT else ImageFont.load_default()
    d.text(p(60, 62), str(secs), fill=WHITE, font=font, anchor="mm")


def chapters(d):
    for y in (44, 60, 76):
        d.ellipse([p(36, y - 4), p(44, y + 4)], fill=WHITE)
        d.rectangle([p(52, y - 3), p(84, y + 3)], fill=WHITE)


def moon(d):
    d.ellipse([p(36, 34), p(86, 84)], fill=WHITE)
    d.ellipse([p(50, 26), p(96, 72)], fill=(0, 0, 0, 0))


def speed(d):
    d.arc([p(32, 38), p(88, 94)], start=200, end=340, fill=WHITE, width=6 * S)
    d.line([p(60, 66), p(76, 48)], fill=WHITE, width=6 * S)
    d.ellipse([p(55, 61), p(65, 71)], fill=WHITE)


ICONS = {"play": play, "pause": pause, "prev": prev, "next": nxt, "chapters": chapters,
         "sleep": moon, "speed": speed,
         "back15": lambda d: skip(d, 15, False), "fwd30": lambda d: skip(d, 30, True)}

for name, draw in ICONS.items():
    for prefix, bg in (("nf", QUIET), ("f", VIOLET)):
        im, d = canvas(bg)
        if name == "sleep":  # the cut-out has to show the circle, not hole through it
            layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            ld.ellipse([p(36, 34), p(86, 84)], fill=WHITE)
            ld.ellipse([p(50, 26), p(96, 72)], fill=(0, 0, 0, 0))
            im.alpha_composite(layer)
        else:
            draw(d)
        im = im.resize((SIZE, SIZE), Image.LANCZOS)
        im.save(os.path.join(OUT, "%s_%s.png" % (prefix, name)))

# plain shapes the window uses for panels and the progress bar
Image.new("RGBA", (8, 8), WHITE).save(os.path.join(OUT, "white.png"))
print("icons in", os.path.normpath(OUT))
