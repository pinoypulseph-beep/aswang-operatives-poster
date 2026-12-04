"""Render promo cards (1080x1350 JPG, Instagram 4:5) from cards.yml.

Usage: python make_cards.py cards.yml OUTPUT_DIR [--only NAME ...]
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
FONTS = Path(__file__).resolve().parent / "fonts"

BRAND = Path(__file__).resolve().parent / "brand"

# Colours taken from the Aswang Operatives cover
INK = (242, 240, 236)  # main text
DIM = (158, 154, 148)  # secondary text
FAINT = (62, 60, 60)  # rules and frames
RED = (248, 20, 20)  # the cover's red
STAMP = (222, 26, 26)
BG_TOP, BG_BOTTOM = (14, 10, 10), (3, 3, 3)

MARGIN = 96


def font(name: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    files = {
        "serif": "EBGaramond[wght].ttf",
        "serif-italic": "EBGaramond-Italic[wght].ttf",
        "sans": "Oswald[wght].ttf",
        "mono": "JetBrainsMono-Regular.ttf",
        "mono-bold": "JetBrainsMono-Bold.ttf",
    }
    f = ImageFont.truetype(str(FONTS / files[name]), size)
    if weight is not None:
        f.set_variation_by_axes([weight])
    return f


# --- background ---------------------------------------------------------------


def background(seed: int, glow=(64, 6, 6)) -> Image.Image:
    img = Image.new("RGB", (W, H))
    px = img.load()
    for y in range(H):
        t = y / H
        row = tuple(round(BG_TOP[i] * (1 - t) + BG_BOTTOM[i] * t) for i in range(3))
        for x in range(W):
            px[x, y] = row
    # a faint red glow, like the rim light on the cover
    glow_layer = Image.new("RGB", (W, H), glow)
    mask = Image.new("L", (W, H), 0)
    gx, gy = (W * 0.78, H * 0.12) if seed % 2 else (W * 0.2, H * 0.1)
    ImageDraw.Draw(mask).ellipse([gx - 520, gy - 520, gx + 520, gy + 520], fill=120)
    mask = mask.filter(ImageFilter.GaussianBlur(220))
    img = Image.composite(glow_layer, img, mask)
    # vignette
    vig = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vig).ellipse([-260, -200, W + 260, H + 200], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(180))
    img = Image.composite(img, Image.new("RGB", (W, H), (0, 0, 0)), vig)
    # film grain
    noise = Image.effect_noise((W, H), 40).convert("RGB")
    img = Image.blend(img, noise, 0.045)
    return img


def corner_ticks(d: ImageDraw.ImageDraw, color=RED, inset=48, length=46, width=3) -> None:
    for x, y, sx, sy in [(inset, inset, 1, 1), (W - inset, inset, -1, 1), (inset, H - inset, 1, -1), (W - inset, H - inset, -1, -1)]:
        d.line([(x, y), (x + sx * length, y)], fill=color, width=width)
        d.line([(x, y), (x, y + sy * length)], fill=color, width=width)


# --- text helpers -------------------------------------------------------------


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        words, line = para.split(), ""
        for word in words:
            trial = f"{line} {word}".strip()
            if f.getlength(trial) <= width or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def fit(text: str, face: str, max_size: int, min_size: int, width: int, height: int, leading: float, weight=None):
    """Largest font size at which the wrapped text fits the box."""
    for size in range(max_size, min_size - 1, -2):
        f = font(face, size, weight)
        lines = wrap(text, f, width)
        if len(lines) * size * leading <= height:
            return f, lines, size
    f = font(face, min_size, weight)
    return f, wrap(text, f, width), min_size


def draw_lines(d, lines, f, x, y, size, leading, fill, align="left", width=None) -> int:
    for line in lines:
        lx = x
        if align == "center" and width:
            lx = x + (width - f.getlength(line)) / 2
        d.text((lx, y), line, font=f, fill=fill)
        y += round(size * leading)
    return y


def tracked(d, xy, text, f, fill, tracking=0.12, anchor_right=False) -> float:
    """Letter-spaced caps (labels). Returns the drawn width."""
    size = f.size
    widths = [f.getlength(ch) + size * tracking for ch in text]
    total = sum(widths) - size * tracking
    x, y = xy
    if anchor_right:
        x -= total
    for ch, w in zip(text, widths):
        d.text((x, y), ch, font=f, fill=fill)
        x += w
    return total


_LOGO: Image.Image | None = None


def logo(width: int) -> Image.Image:
    global _LOGO
    if _LOGO is None:
        _LOGO = Image.open(BRAND / "logo.png").convert("RGBA")
    return _LOGO.resize((width, round(_LOGO.height * width / _LOGO.width)), Image.LANCZOS)


def footer(img: Image.Image, d: ImageDraw.ImageDraw, card: dict, series: dict) -> None:
    y = H - 236
    d.line([(MARGIN, y), (W - MARGIN, y)], fill=FAINT, width=2)
    mark = logo(360)
    top = y + 28
    img.paste(mark, (MARGIN - 4, top), mark)
    f = font("sans", 23, 400)
    lines = [(t, DIM) for t in series.get("tagline", [])] + [("", DIM)] + [
        (t, RED) for t in card.get("footer", series.get("footer", []))
    ]
    block = len(lines) * 32
    ly = top + (mark.height - block) / 2
    for text, color in lines:
        if text:
            tracked(d, (W - MARGIN, ly), text.upper(), f, color, tracking=0.14, anchor_right=True)
        ly += 32


def kicker(d, text: str, y: int = 120) -> None:
    f = font("mono", 26)
    d.rectangle([MARGIN, y + 8, MARGIN + 14, y + 22], fill=RED)
    tracked(d, (MARGIN + 30, y), text.upper(), f, RED, tracking=0.08)


# --- card types ---------------------------------------------------------------


def quote_card(card: dict, series: dict, seed: int) -> Image.Image:
    img = background(seed)
    d = ImageDraw.Draw(img)
    corner_ticks(d)
    kicker(d, card["kicker"])

    top, bottom = 250, H - 290
    box_w = W - 2 * MARGIN
    f, lines, size = fit(card["quote"], "serif", 78, 44, box_w, bottom - top - 140, 1.28, weight=480)
    text_h = len(lines) * size * 1.28
    y = top + 70 + max(0, (bottom - top - 140 - text_h) / 2)
    # big opening quote mark, just above the text
    d.text((MARGIN - 8, y - 190), "“", font=font("serif", 220, 500), fill=RED)
    y = draw_lines(d, lines, f, MARGIN, y, size, 1.28, INK)
    if card.get("by"):
        d.line([(MARGIN, y + 34), (MARGIN + 60, y + 34)], fill=RED, width=3)
        tracked(d, (MARGIN + 80, y + 16), card["by"].upper(), font("sans", 32, 500), DIM, tracking=0.14)
    footer(img, d, card, series)
    return img


def hook_card(card: dict, series: dict, seed: int) -> Image.Image:
    img = background(seed, glow=(96, 8, 8))
    d = ImageDraw.Draw(img)
    corner_ticks(d)
    kicker(d, card["kicker"])
    box_w = W - 2 * MARGIN
    hf, hlines, hsize = fit(card["headline"].upper(), "sans", card.get("headline_max", 190), 80, box_w, 560, 1.02, weight=700)
    y = 300
    glyph_bottom = y
    for line in hlines:
        d.text((MARGIN - 4, y), line, font=hf, fill=INK)
        glyph_bottom = d.textbbox((MARGIN - 4, y), line, font=hf)[3]
        y += round(hsize * 1.02)
    y = glyph_bottom + 44
    d.rectangle([MARGIN, y, MARGIN + 120, y + 8], fill=RED)
    if card.get("body"):
        bf, blines, bsize = fit(card["body"], "serif", 48, 34, box_w, H - 300 - (y + 50), 1.32, weight=450)
        draw_lines(d, blines, bf, MARGIN, y + 50, bsize, 1.32, DIM)
    footer(img, d, card, series)
    return img


def dossier_card(card: dict, series: dict, seed: int) -> Image.Image:
    img = background(seed)
    d = ImageDraw.Draw(img)
    corner_ticks(d, color=FAINT)
    kicker(d, card.get("kicker", "Personnel file"))

    y = 210
    d.text((MARGIN, y), card["person"].upper(), font=font("sans", 92, 700), fill=INK)
    y += 120
    if card.get("aka"):
        tracked(d, (MARGIN, y), card["aka"].upper(), font("sans", 34, 400), RED, tracking=0.18)
        y += 70
    d.line([(MARGIN, y), (W - MARGIN, y)], fill=FAINT, width=2)
    y += 36

    label_f, value_f = font("mono", 28), font("mono-bold", 30)
    for label, value in card["fields"]:
        d.text((MARGIN, y), label.upper(), font=label_f, fill=DIM)
        vx = MARGIN + 290
        if value == "REDACTED":
            d.rectangle([vx, y + 2, vx + 330, y + 36], fill=(0, 0, 0))
        else:
            d.text((vx, y), str(value).upper(), font=value_f, fill=INK)
        y += 58
    y += 20
    d.line([(MARGIN, y), (W - MARGIN, y)], fill=FAINT, width=2)
    y += 40

    if card.get("notes"):
        nf, nlines, nsize = fit(card["notes"], "serif", 44, 32, W - 2 * MARGIN, 260, 1.3, weight=450)
        y = draw_lines(d, nlines, nf, MARGIN, y, nsize, 1.3, INK) + 24
    if card.get("quote"):
        qf, qlines, qsize = fit(f"“{card['quote']}”", "serif-italic", 42, 30, W - 2 * MARGIN - 30, H - 260 - y, 1.3, weight=450)
        d.rectangle([MARGIN, y + 6, MARGIN + 5, y + len(qlines) * qsize * 1.3 - 6], fill=RED)
        draw_lines(d, qlines, qf, MARGIN + 30, y, qsize, 1.3, DIM)

    # rubber stamp
    if card.get("stamp"):
        sf = font("sans", 52, 700)
        text = card["stamp"].upper()
        sw = round(sf.getlength(text)) + 60
        stamp = Image.new("RGBA", (sw, 104), (0, 0, 0, 0))
        sd = ImageDraw.Draw(stamp)
        sd.rounded_rectangle([5, 5, sw - 5, 99], radius=10, outline=STAMP + (225,), width=6)
        sd.text((30, 14), text, font=sf, fill=STAMP + (225,))
        stamp = stamp.rotate(-8, expand=True, resample=Image.BICUBIC)
        img.paste(stamp, (W - stamp.width - 70, 150), stamp)
    footer(img, d, card, series)
    return img


def cover_card(card: dict, series: dict, seed: int) -> Image.Image:
    img = background(seed, glow=(120, 10, 10))
    cover = Image.open(BRAND / "cover.jpg").convert("RGB")
    ch = 1050
    cw = round(cover.width * ch / cover.height)
    cover = cover.resize((cw, ch), Image.LANCZOS)
    x, y = (W - cw) // 2, 64
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).rectangle([x - 6, y - 6, x + cw + 6, y + ch + 6], fill=150)
    glow = glow.filter(ImageFilter.GaussianBlur(48))
    img = Image.composite(Image.new("RGB", (W, H), (150, 8, 8)), img, glow)
    img.paste(cover, (x, y))
    d = ImageDraw.Draw(img)
    corner_ticks(d)
    ty = y + ch + 44
    for text, color, size in [(card.get("line1", ""), INK, 30), (card.get("line2", ""), RED, 25)]:
        if text:
            f = font("sans", size, 500)
            width = sum(f.getlength(c) + size * 0.16 for c in text.upper()) - size * 0.16
            tracked(d, ((W - width) / 2, ty), text.upper(), f, color, tracking=0.16)
            ty += size + 22
    return img


def release_card(card: dict, series: dict, seed: int) -> Image.Image:
    """New-chapter announcement: big chapter number, title, NOW LIVE."""
    img = background(seed, glow=(90, 8, 8))
    d = ImageDraw.Draw(img)
    corner_ticks(d)
    kicker(d, card.get("kicker", "New chapter"))
    tracked(d, (MARGIN, 230), "CHAPTER", font("sans", 46, 500), DIM, tracking=0.3)
    num = font("sans", 380, 700)
    d.text((MARGIN - 14, 250), str(card["chapter"]), font=num, fill=INK)
    bottom = d.textbbox((MARGIN - 14, 250), str(card["chapter"]), font=num)[3]
    tf, tlines, tsize = fit(card["title"], "serif", 92, 52, W - 2 * MARGIN, 230, 1.15, weight=500)
    y = draw_lines(d, tlines, tf, MARGIN, bottom + 36, tsize, 1.15, INK)
    d.rectangle([MARGIN, y + 26, MARGIN + 120, y + 34], fill=RED)
    tracked(d, (MARGIN, y + 62), card.get("status", "Now live").upper(), font("sans", 54, 600), RED, tracking=0.12)
    for i, key in enumerate(("note", "note2")):
        if card.get(key):
            tracked(d, (MARGIN, y + 140 + i * 44), card[key].upper(), font("sans", 28, 400), DIM, tracking=0.14)
    footer(img, d, card, series)
    return img


RENDERERS = {"quote": quote_card, "hook": hook_card, "dossier": dossier_card, "cover": cover_card, "release": release_card}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    spec = yaml.safe_load(args.spec.read_text(encoding="utf-8"))
    series = spec["series"]
    args.out.mkdir(parents=True, exist_ok=True)
    for n, card in enumerate(spec["cards"]):
        if args.only and card["name"] not in args.only:
            continue
        img = RENDERERS[card["type"]](card, series, n)
        path = args.out / f"{card['name']}.jpg"
        img.save(path, "JPEG", quality=90, optimize=True, progressive=True)
        print(f"{path}  {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
