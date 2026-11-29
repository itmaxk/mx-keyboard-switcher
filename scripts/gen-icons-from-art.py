#!/usr/bin/env python3
"""Build the app icon from the artwork and the flat tray icons.

The app icon is the rendered mark in `assets/art/icon.jpg` (RU and EN around the
"mx" badge), cropped to the mark, rounded and written as `icon.ico` (one render
per size) plus a self-contained `icon.svg`.

The tray icons cannot be photographic: the notification area asks for a 16px
icon at 96 DPI and scales that request with the system DPI, where a render's
keyboard, 3D arrows and glow turn into mush. They are therefore drawn flat
instead — a coloured rounded card with a bold white key label, one colour per
layout:

  EN   bordeaux card, "EN"
  RU   navy card, "RU"
  other graphite card, "mx"

Each set is written at 16, 24 and 32 pixels so the app can hand the shell a
native bitmap for the requested size (see `tray_icon_size_index` in
`crates/mxks-app/src/tray.rs`) instead of resampling a single one. Letters come
from Pillow's bundled scalable font rather than a system font, so the result is
identical on Windows, Linux and macOS; a stroke on top of the regular weight
thickens it without shipping a font file, and a small gap is inserted between
letters so E/N and R/U stay apart at 16px. macOS template variants are the same
letters with an alpha-only mask, because the menu bar tints templates with the
system colour.

Requires Pillow: `python -m pip install pillow`. Outputs go to
`crates/mxks-app/assets`.
"""

import base64
import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

APP = Path(__file__).resolve().parent.parent
ASSETS = APP / "crates" / "mxks-app" / "assets"
ART = ASSETS / "art"

# Fraction box of the mark inside art/icon.jpg.
MARK = (0.081, 0.081, 0.926, 0.907)

# The renders' own background, sampled at the corners; padding the crop with it
# keeps the plate a solid square instead of a ragged one.
BACKDROP = (30, 30, 37)

TRAY_SIZES = (16, 24, 32)
SUPERSAMPLE = 8

# layout key -> (card top, card bottom, key label)
LAYOUTS = {
    "en": ((0x93, 0x22, 0x2F), (0x5A, 0x12, 0x1C), "EN"),
    "ru": ((0x1D, 0x3E, 0x76), (0x0A, 0x17, 0x30), "RU"),
    "none": ((0x3B, 0x40, 0x4B), (0x22, 0x25, 0x2C), "mx"),
}

# Share of the card the label spans, the gap between letters and the stroke,
# both as shares of the font size. Tuned at 16px, where the tray really draws.
LABEL_WIDTH = 0.76
LABEL_GAP = 0.09
LABEL_STROKE = 0.065
CARD_RADIUS = 0.20


def load(name):
    return Image.open(ART / name).convert("RGB")


def crop_fraction(image, box):
    w, h = image.size
    l, t, r, b = box
    return image.crop((round(l * w), round(t * h), round(r * w), round(b * h)))


def rounded_mask(size, radius, supersample=4):
    """Antialiased rounded-rectangle mask for a `size` square."""
    big = size * supersample
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, big - 1, big - 1),
        radius=round(size * radius) * supersample,
        fill=255,
    )
    return mask.resize((size, size), Image.LANCZOS)


def plate(image, box, pad, radius, size):
    """Crop `box` out of `image`, pad it to a square on the backdrop, round it.

    The mask is drawn at the target size so corners stay crisp at 16px, and the
    backdrop reaches the edge everywhere, so scaling leaves no fringe.
    """
    crop = crop_fraction(image, box)
    w, h = crop.size
    side = round(max(w, h) * (1 + pad))
    canvas = Image.new("RGB", (side, side), BACKDROP)
    canvas.paste(crop, ((side - w) // 2, (side - h) // 2))
    if side != size:
        canvas = canvas.resize((size, size), Image.LANCZOS)
    out = canvas.convert("RGBA")
    out.putalpha(rounded_mask(size, radius))
    return out


def app_icon(size):
    return plate(load("icon.jpg"), MARK, 0.02, 0.20, size)


def gradient_card(size, top, bottom):
    big = size * SUPERSAMPLE
    column = Image.new("RGB", (1, big))
    for y in range(big):
        t = y / (big - 1)
        column.putpixel(
            (0, y), tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        )
    card = column.resize((big, big)).convert("RGBA")
    card.putalpha(rounded_mask(big, CARD_RADIUS, 1))
    return card


def key_label(text, size):
    """White key label, sized to LABEL_WIDTH of the card and optically centred.

    Letters are drawn one by one to get a real gap between them; a single
    `text` call would set them at the font's natural (tighter) sidebearings,
    which merges E/N and R/U into a blob at 16px.
    """
    big = size * SUPERSAMPLE
    target = big * LABEL_WIDTH

    def layout(font):
        gap = font.size * LABEL_GAP
        widths = [font.getlength(character) for character in text]
        return widths, gap, sum(widths) + gap * (len(text) - 1)

    lo, hi, font_size = 1, big * 2, 1
    while lo <= hi:
        middle = (lo + hi) // 2
        font = ImageFont.load_default(middle)
        _, _, width = layout(font)
        if width + 2 * round(middle * LABEL_STROKE) <= target:
            font_size, lo = middle, middle + 1
        else:
            hi = middle - 1

    font = ImageFont.load_default(font_size)
    widths, gap, width = layout(font)
    stroke = max(1, round(font_size * LABEL_STROKE))
    left, top, _, bottom = font.getbbox(text)
    label = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(label)
    x = (big - width) / 2 - left
    y = big / 2 - (top + bottom) / 2
    for character, advance in zip(text, widths):
        draw.text(
            (x, y),
            character,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=stroke,
            stroke_fill=(255, 255, 255, 255),
        )
        x += advance + gap
    return label


def tray_icon(layout, size):
    top, bottom, text = LAYOUTS[layout]
    big = Image.alpha_composite(
        gradient_card(size, top, bottom), key_label(text, size)
    )
    return big.resize((size, size), Image.LANCZOS)


def tray_template(layout, size):
    """Alpha-only mask of the label for the macOS menu bar."""
    label = key_label(LAYOUTS[layout][2], size)
    template = Image.new("RGBA", label.size, (0, 0, 0, 255))
    template.putalpha(label.split()[3])
    return template.resize((size, size), Image.LANCZOS)


def png_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def write_svg(png, size):
    """Self-contained SVG wrapping the icon raster, so both stay in sync."""
    data = base64.b64encode(png).decode("ascii")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink" width="{size}" height="{size}" '
        f'viewBox="0 0 {size} {size}">\n'
        "  <!-- Generated by scripts/gen-icons-from-art.py from assets/art. -->\n"
        f'  <image width="{size}" height="{size}" xlink:href="data:image/png;base64,{data}"/>\n'
        "</svg>\n"
    )


def main():
    if not ART.is_dir():
        sys.exit(f"missing artwork directory: {ART}")

    # Windows executable icon: one rounded render per size, so 16px stays crisp.
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = [app_icon(size) for size in sizes]
    frames[-1].save(
        ASSETS / "icon.ico",
        format="ICO",
        sizes=[(size, size) for size in sizes],
        append_images=frames[:-1],
    )
    (ASSETS / "icon.svg").write_text(
        write_svg(png_bytes(app_icon(256)), 256), encoding="utf-8"
    )

    tray = {}
    for layout in LAYOUTS:
        for size in TRAY_SIZES:
            tray[f"tray-{layout}-{size}.png"] = tray_icon(layout, size)
            tray[f"tray-{layout}-template-{size}.png"] = tray_template(layout, size)

    for name, image in tray.items():
        (ASSETS / name).write_bytes(png_bytes(image))

    # Drop icons from the previous single-size layout so nothing stale ships.
    for stale in ASSETS.glob("tray-*.png"):
        if stale.name not in tray:
            stale.unlink()

    print(f"wrote icon.ico, icon.svg and {len(tray)} tray icons to {ASSETS}")


if __name__ == "__main__":
    main()
