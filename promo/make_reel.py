"""Render short vertical Reels (1080x1920 MP4, H.264 + AAC) from reels.yml.

Types:
  quote  - kicker, a quote revealed word by word (use \\n for dialogue lines), speaker
  hook   - kicker, a big headline, then a short paragraph revealed word by word
  cover  - the book cover with a slow push-in and two lines of text
Every reel ends on the logo and where to read (a reel can set its own
tagline_line, cta1 and cta2 to replace those lines). The soundtrack (low drone +
heartbeat) is generated here, so there are no music rights involved.

Writes NAME.mp4 and NAME.json ({"seconds", "thumb_ms"}) for each reel.
Usage: python promo/make_reel.py promo/reels.yml content/media [--only NAME ...]
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
import yaml
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
FONTS, BRAND = HERE / "fonts", HERE / "brand"
W, H, FPS = 1080, 1920, 30
MARGIN = 100
INK, DIM, RED = (242, 240, 236), (158, 154, 148), (248, 20, 20)


def font(name: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    files = {"serif": "EBGaramond[wght].ttf", "sans": "Oswald[wght].ttf", "mono": "JetBrainsMono-Regular.ttf"}
    f = ImageFont.truetype(str(FONTS / files[name]), size)
    if weight is not None:
        f.set_variation_by_axes([weight])
    return f


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


# --- background --------------------------------------------------------------


def base_background(seed: int) -> Image.Image:
    bw, bh = int(W * 1.12), int(H * 1.12)
    y = np.linspace(0, 1, bh)[:, None]
    top, bottom = np.array([16, 9, 9]), np.array([3, 3, 3])
    arr = (top * (1 - y) + bottom * y)[:, None, :].repeat(bw, axis=1)
    img = Image.fromarray(arr.astype("uint8"), "RGB")
    glow = Image.new("L", (bw, bh), 0)
    gx, gy = (bw * 0.75, bh * 0.2) if seed % 2 else (bw * 0.25, bh * 0.18)
    ImageDraw.Draw(glow).ellipse([gx - 700, gy - 700, gx + 700, gy + 700], fill=140)
    img = Image.composite(Image.new("RGB", (bw, bh), (110, 8, 8)), img, glow.filter(ImageFilter.GaussianBlur(260)))
    vig = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(vig).ellipse([-300, -200, bw + 300, bh + 200], fill=255)
    return Image.composite(img, Image.new("RGB", (bw, bh), (0, 0, 0)), vig.filter(ImageFilter.GaussianBlur(220)))


def frame_bg(base: Image.Image, t: float, total: float, grain: list[Image.Image], i: int) -> Image.Image:
    z = 1.0 + 0.06 * (t / total)
    cw, ch = int(base.width / z), int(base.height / z)
    ox = (base.width - cw) / 2 + 20 * math.sin(t / total * math.pi)
    oy = (base.height - ch) / 2
    img = base.crop((int(ox), int(oy), int(ox) + cw, int(oy) + ch)).resize((W, H), Image.BILINEAR)
    return Image.blend(img, grain[(i // 4) % len(grain)], 0.03)


# --- text blocks ---------------------------------------------------------------


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[list[str]]:
    lines: list[list[str]] = []
    for para in text.split("\n"):
        line: list[str] = []
        for word in para.split():
            if line and f.getlength(" ".join(line + [word])) > width:
                lines.append(line)
                line = [word]
            else:
                line.append(word)
        lines.append(line)
    return lines


def block(text: str, face: str, weight: int, max_size: int, min_size: int, max_h: int, leading: float):
    """Fit text in the column; return font, word offsets [(word, dx, dy)], height."""
    col = W - 2 * MARGIN
    for size in range(max_size, min_size - 1, -2):
        f = font(face, size, weight)
        lines = wrap(text, f, col)
        lh = int(size * leading)
        widest = max((f.getlength(w) for line in lines for w in line), default=0)
        if len(lines) * lh <= max_h and widest <= col:
            break
    words, space = [], f.getlength(" ")
    bottom = 0
    for li, line in enumerate(lines):
        x = 0.0
        for w in line:
            words.append((w, x, li * lh))
            x += f.getlength(w) + space
        if line:
            bottom = max(bottom, li * lh + f.getbbox(" ".join(line))[3])
    return f, words, max(bottom, len(lines) * lh if face == "serif" else bottom)


def tracked(d, xy, text, f, fill, tracking=0.12, center=False):
    widths = [f.getlength(c) + f.size * tracking for c in text]
    x, y = xy
    if center:
        x = (W - (sum(widths) - f.size * tracking)) / 2
    for c, w in zip(text, widths):
        d.text((x, y), c, font=f, fill=fill)
        x += w


def end_card(layer: Image.Image, d: ImageDraw.ImageDraw, logo: Image.Image, series: dict, t: float, t_end: float) -> None:
    a = ease((t - t_end - 0.3) / 0.8)
    if a <= 0:
        return
    lg = logo.copy()
    lg.putalpha(lg.getchannel("A").point(lambda v: int(v * a)))
    layer.alpha_composite(lg, ((W - lg.width) // 2, 640))
    for j, (txt, col, size, wt) in enumerate([(series["tagline_line"], DIM, 34, 400), (series["cta1"], RED, 46, 500), (series["cta2"], INK, 34, 400)]):
        aa = ease((t - t_end - 0.6 - j * 0.35) / 0.6)
        tracked(d, (0, 980 + j * 80 + (30 if j else 0)), txt.upper(), font("sans", size, wt), col + (int(255 * aa),), 0.14, center=True)


def render_text_reel(spec: dict, series: dict, seed: int, out_dir: Path) -> tuple[float, float]:
    kind = spec.get("type", "quote")
    blocks = []  # (font, words, height, start, per_word, color, dy_offset)
    if kind == "hook":
        hf, hw, hh = block(spec["headline"].upper(), "sans", 700, 170, 80, 520, 1.0)
        bf, bw, bh = block(spec.get("body", ""), "serif", 450, 58, 40, 640, 1.3)
        blocks = [[hf, hw, hh, 1.4, 0.16, INK], [bf, bw, bh, None, spec.get("per_word", 0.2), DIM]]
        gap = 90
    else:
        qf, qw, qh = block(spec["quote"], "serif", 480, 96, 52, 960, 1.3)
        blocks = [[qf, qw, qh, 1.6, spec.get("per_word", 0.28), INK]]
        gap = 0
    total_h = sum(b[2] for b in blocks) + gap * (len(blocks) - 1) + (90 if spec.get("by") else 0)
    y = max(500 if kind == "quote" else 420, (H - total_h) / 2 - 120)
    t = blocks[0][3]
    for b in blocks:
        if b[3] is None:
            b[3] = t + 0.3
        b.append(y)
        y += b[2] + gap
        t = b[3] + len(b[1]) * b[4]
    t_by = t + 0.4
    t_end = t_by + spec.get("hold", 3.0) + (0 if spec.get("by") else -0.4)
    total = t_end + 4.0

    base = base_background(seed)
    rng = np.random.default_rng(seed)
    grain = [Image.fromarray(rng.integers(0, 255, (H, W), dtype="uint8"), "L").convert("RGB") for _ in range(6)]
    logo = Image.open(BRAND / "logo.png").convert("RGBA")
    logo = logo.resize((760, round(logo.height * 760 / logo.width)), Image.LANCZOS)
    kf, byf, mark_f = font("mono", 34), font("sans", 40, 500), font("serif", 240, 500)
    by_y = y + 10

    for i in range(int(total * FPS)):
        tt = i / FPS
        img = frame_bg(base, tt, total, grain, i)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        out = 1 - ease((tt - t_end) / 0.6)
        if out > 0:
            if spec.get("kicker"):
                shown = spec["kicker"].upper()[: int(max(0, tt - 0.4) * 28)]
                d.rectangle([MARGIN, 236, MARGIN + 16, 252], fill=RED + (int(255 * out),))
                tracked(d, (MARGIN + 34, 226), shown, kf, RED + (int(255 * out),), 0.08)
            if kind == "quote":
                a = ease((tt - blocks[0][3] + 0.4) / 0.5) * out
                d.text((MARGIN - 10, blocks[0][6] - 210), "“", font=mark_f, fill=RED + (int(255 * a),))
            for f, words, _h, start, per, color, top in blocks:
                for k, (w, dx, dy) in enumerate(words):
                    a = ease((tt - (start + k * per)) / 0.35) * out
                    if a > 0:
                        d.text((MARGIN + dx, top + dy + 14 * (1 - a)), w, font=f, fill=color + (int(255 * a),))
            if kind == "hook":
                a = ease((tt - blocks[0][3] - 0.3) / 0.4) * out
                bar_y = blocks[1][6] - gap / 2 - 2
                d.rectangle([MARGIN, bar_y, MARGIN + int(120 * a), bar_y + 8], fill=RED + (int(255 * a),))
            if spec.get("by"):
                a = ease((tt - t_by) / 0.6) * out
                while byf.size > 24 and sum(byf.getlength(c) + byf.size * 0.14 for c in spec["by"].upper()) > W - 2 * MARGIN - 92:
                    byf = font("sans", byf.size - 2, 500)
                d.line([(MARGIN, by_y + 26), (MARGIN + 70, by_y + 26)], fill=RED + (int(255 * a),), width=4)
                tracked(d, (MARGIN + 92, by_y), spec["by"].upper(), byf, DIM + (int(255 * a),), 0.14)
        end_card(layer, d, logo, series, tt, t_end)
        Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB").save(out_dir / f"f{i:05d}.jpg", quality=92)
    return total, t_end - 0.3


def render_cover_reel(spec: dict, series: dict, seed: int, out_dir: Path) -> tuple[float, float]:
    total = spec.get("seconds", 11.0)
    t_end = total - 4.0
    base = base_background(seed)
    rng = np.random.default_rng(seed)
    grain = [Image.fromarray(rng.integers(0, 255, (H, W), dtype="uint8"), "L").convert("RGB") for _ in range(6)]
    cover = Image.open(BRAND / "cover.jpg").convert("RGB")
    logo = Image.open(BRAND / "logo.png").convert("RGBA")
    logo = logo.resize((760, round(logo.height * 760 / logo.width)), Image.LANCZOS)
    for i in range(int(total * FPS)):
        tt = i / FPS
        img = frame_bg(base, tt, total, grain, i)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        out = 1 - ease((tt - t_end) / 0.6)
        if out > 0:
            z = 1.0 + 0.05 * tt / total
            ch = int(1300 * z)
            cw = round(cover.width * ch / cover.height)
            cv = cover.resize((cw, ch), Image.BILINEAR).convert("RGBA")
            cv.putalpha(int(255 * ease(tt / 1.2) * out))
            layer.alpha_composite(cv, ((W - cw) // 2, 200 - (ch - 1300) // 2))
            for j, key in enumerate(("line1", "line2")):
                if spec.get(key):
                    a = ease((tt - 1.8 - j * 0.6) / 0.6) * out
                    tracked(d, (0, 1580 + j * 70), spec[key].upper(), font("sans", 40 if j == 0 else 34, 500),
                            (INK if j == 0 else RED) + (int(255 * a),), 0.14, center=True)
        end_card(layer, d, logo, series, tt, t_end)
        Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB").save(out_dir / f"f{i:05d}.jpg", quality=92)
    return total, 2.8


# --- sound -------------------------------------------------------------------


def soundtrack(total: float, path: Path, seed: int) -> None:
    sr = 44100
    t = np.arange(int(total * sr)) / sr
    rng = np.random.default_rng(seed)
    drone = (0.35 * np.sin(2 * np.pi * 55 * t) + 0.25 * np.sin(2 * np.pi * 55.6 * t)
             + 0.18 * np.sin(2 * np.pi * 82.4 * t)) * (0.75 + 0.25 * np.sin(2 * np.pi * 0.15 * t))
    hiss = np.convolve(rng.normal(0, 1, len(t)), np.ones(400) / 400, mode="same") * 0.6
    beat = np.zeros_like(t)
    for start in np.arange(1.0, total - 3.0, 1.0):
        for off, amp in ((0.0, 1.0), (0.22, 0.7)):
            s, n = int((start + off) * sr), int(0.18 * sr)
            if s + n < len(beat):
                beat[s:s + n] += amp * np.exp(-np.linspace(0, 9, n)) * np.sin(2 * np.pi * np.linspace(0, 0.18, n) * 48)
    mix = 0.5 * drone + 0.15 * hiss + 0.9 * beat
    mix = mix * np.minimum(1, np.minimum(t / 1.5, (total - t) / 2.0))
    mix = mix / max(1e-9, np.max(np.abs(mix))) * 0.8
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((mix * 32767).astype("<i2").tobytes())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    doc = yaml.safe_load(a.spec.read_text(encoding="utf-8"))
    a.out.mkdir(parents=True, exist_ok=True)
    for n, spec in enumerate(doc["reels"]):
        if a.only and spec["name"] not in a.only:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            render = render_cover_reel if spec.get("type") == "cover" else render_text_reel
            # A Reel can replace the end-card lines (e.g. engagement Reels with no reading CTA).
            series = {**doc["series"], **{k: spec[k] for k in ("tagline_line", "cta1", "cta2") if k in spec}}
            total, thumb = render(spec, series, n + 7, tmp)
            soundtrack(total, tmp / "audio.wav", n)
            out = a.out / f"{spec['name']}.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmp / "f%05d.jpg"),
                 "-i", str(tmp / "audio.wav"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
                 "-preset", "slow", "-crf", "26", "-maxrate", "5M", "-bufsize", "10M",
                 "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart", "-shortest", str(out)],
                check=True,
            )
        (a.out / f"{spec['name']}.json").write_text(json.dumps({"seconds": round(total, 2), "thumb_ms": int(thumb * 1000)}))
        print(f"{out.name}  {out.stat().st_size // 1024} KB  {total:.1f}s  thumb {thumb:.1f}s")


if __name__ == "__main__":
    main()
