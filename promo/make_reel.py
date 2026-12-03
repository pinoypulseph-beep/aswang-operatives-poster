"""Render short vertical Reels (1080x1920 MP4, H.264 + AAC) from reels.yml.

Each reel: a typed kicker, a quote that appears word by word over a slowly
drifting background, the speaker, then an end card with the logo and where to
read. The soundtrack (low drone + heartbeat) is generated here, so there are
no music rights to worry about.

Usage: python promo/make_reel.py promo/reels.yml content/media [--only NAME ...]
"""
from __future__ import annotations

import argparse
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


# --- picture -----------------------------------------------------------------


def base_background(seed: int) -> Image.Image:
    """A slightly oversized dark backdrop with a red glow, panned/zoomed per frame."""
    bw, bh = int(W * 1.12), int(H * 1.12)
    y = np.linspace(0, 1, bh)[:, None]
    top, bottom = np.array([16, 9, 9]), np.array([3, 3, 3])
    arr = (top * (1 - y) + bottom * y)[:, None, :].repeat(bw, axis=1)
    img = Image.fromarray(arr.astype("uint8"), "RGB")
    glow = Image.new("L", (bw, bh), 0)
    gx, gy = (bw * 0.75, bh * 0.2) if seed % 2 else (bw * 0.25, bh * 0.18)
    ImageDraw.Draw(glow).ellipse([gx - 700, gy - 700, gx + 700, gy + 700], fill=140)
    glow = glow.filter(ImageFilter.GaussianBlur(260))
    img = Image.composite(Image.new("RGB", (bw, bh), (110, 8, 8)), img, glow)
    vig = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(vig).ellipse([-300, -200, bw + 300, bh + 200], fill=255)
    return Image.composite(img, Image.new("RGB", (bw, bh), (0, 0, 0)), vig.filter(ImageFilter.GaussianBlur(220)))


def frame_bg(base: Image.Image, t: float, total: float, grain: list[Image.Image], i: int) -> Image.Image:
    z = 1.0 + 0.06 * (t / total)  # slow push in
    cw, ch = int(base.width / z), int(base.height / z)
    ox = (base.width - cw) / 2 + 20 * math.sin(t / total * math.pi)
    oy = (base.height - ch) / 2
    img = base.crop((int(ox), int(oy), int(ox) + cw, int(oy) + ch)).resize((W, H), Image.BILINEAR)
    return Image.blend(img, grain[(i // 4) % len(grain)], 0.03)


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[list[str]]:
    lines, line = [], []
    for word in text.split():
        trial = " ".join(line + [word])
        if line and f.getlength(trial) > width:
            lines.append(line)
            line = [word]
        else:
            line.append(word)
    return lines + [line] if line else lines


def layout_words(text: str, max_size: int, box_h: int) -> tuple[ImageFont.FreeTypeFont, list[tuple[str, float, float]], int]:
    for size in range(max_size, 50, -2):
        f = font("serif", size, 480)
        lines = wrap(text, f, W - 2 * MARGIN)
        lh = int(size * 1.3)
        if len(lines) * lh <= box_h:
            break
    top = (H - len(lines) * lh) / 2 - 80
    words = []
    space = f.getlength(" ")
    for li, line in enumerate(lines):
        x = MARGIN
        for w in line:
            words.append((w, x, top + li * lh))
            x += f.getlength(w) + space
    return f, words, int(top)


def tracked(d: ImageDraw.ImageDraw, xy, text, f, fill, tracking=0.12, center=False) -> None:
    widths = [f.getlength(c) + f.size * tracking for c in text]
    x, y = xy
    if center:
        x = (W - (sum(widths) - f.size * tracking)) / 2
    for c, w in zip(text, widths):
        d.text((x, y), c, font=f, fill=fill)
        x += w


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def render_frames(spec: dict, series: dict, seed: int, out_dir: Path) -> float:
    quote, by, kicker = spec["quote"], spec.get("by", ""), spec.get("kicker", "")
    qf, words, top = layout_words(quote, 96, 900)
    n = len(words)
    t_kicker, t_words0 = 0.4, 1.6
    per_word = spec.get("per_word", 0.28)
    t_words1 = t_words0 + n * per_word
    t_by = t_words1 + 0.5
    t_end = t_by + spec.get("hold", 3.0)
    total = t_end + 4.0
    base = base_background(seed)
    rng = np.random.default_rng(seed)
    grain = [Image.fromarray(rng.integers(0, 255, (H, W), dtype="uint8"), "L").convert("RGB") for _ in range(6)]
    logo = Image.open(BRAND / "logo.png").convert("RGBA")
    logo = logo.resize((760, round(logo.height * 760 / logo.width)), Image.LANCZOS)
    kf, byf, mark_f = font("mono", 34), font("sans", 40, 500), font("serif", 260, 500)

    for i in range(int(total * FPS)):
        t = i / FPS
        img = frame_bg(base, t, total, grain, i)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        # quote section fades out as the end card comes in
        fade_out = 1 - ease((t - t_end) / 0.6)
        if fade_out > 0:
            if kicker:
                shown = kicker.upper()[: int(max(0, t - t_kicker) * 28)]
                d.rectangle([MARGIN, 236, MARGIN + 16, 252], fill=RED + (int(255 * fade_out),))
                tracked(d, (MARGIN + 34, 226), shown, kf, RED + (int(255 * fade_out),), 0.08)
            a = ease((t - t_words0 + 0.4) / 0.5) * fade_out
            d.text((MARGIN - 10, top - 230), "“", font=mark_f, fill=RED + (int(255 * a),))
            for k, (w, x, y) in enumerate(words):
                a = ease((t - (t_words0 + k * per_word)) / 0.35) * fade_out
                if a > 0:
                    d.text((x, y + 14 * (1 - a)), w, font=qf, fill=INK + (int(255 * a),))
            if by:
                a = ease((t - t_by) / 0.6) * fade_out
                last_y = words[-1][2] + qf.size * 1.3 + 40
                d.line([(MARGIN, last_y + 26), (MARGIN + 70, last_y + 26)], fill=RED + (int(255 * a),), width=4)
                tracked(d, (MARGIN + 92, last_y), by.upper(), byf, DIM + (int(255 * a),), 0.14)
        # end card
        a = ease((t - t_end - 0.3) / 0.8)
        if a > 0:
            lg = logo.copy()
            lg.putalpha(lg.getchannel("A").point(lambda v: int(v * a)))
            layer.alpha_composite(lg, ((W - lg.width) // 2, 640))
            sub = font("sans", 34, 400)
            for j, (txt, col, size) in enumerate([(series["tagline_line"], DIM, 34), (series["cta1"], RED, 46), (series["cta2"], INK, 34)]):
                aa = ease((t - t_end - 0.6 - j * 0.35) / 0.6)
                tracked(d, (0, 980 + j * 80 + (30 if j else 0)), txt.upper(), font("sans", size, 500 if j == 1 else 400),
                        col + (int(255 * aa),), 0.14, center=True)
        img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
        img.save(out_dir / f"f{i:05d}.jpg", quality=92)
    return total


# --- sound -------------------------------------------------------------------


def soundtrack(total: float, path: Path, seed: int) -> None:
    sr = 44100
    t = np.arange(int(total * sr)) / sr
    rng = np.random.default_rng(seed)
    drone = (0.35 * np.sin(2 * np.pi * 55 * t) + 0.25 * np.sin(2 * np.pi * 55.6 * t)
             + 0.18 * np.sin(2 * np.pi * 82.4 * t)) * (0.75 + 0.25 * np.sin(2 * np.pi * 0.15 * t))
    hiss = np.convolve(rng.normal(0, 1, len(t)), np.ones(400) / 400, mode="same") * 0.6
    beat = np.zeros_like(t)
    for start in np.arange(1.0, total - 3.0, 1.0):  # lub-dub, 60 bpm
        for off, amp in ((0.0, 1.0), (0.22, 0.7)):
            s = int((start + off) * sr)
            n = int(0.18 * sr)
            if s + n < len(beat):
                env = np.exp(-np.linspace(0, 9, n))
                beat[s:s + n] += amp * env * np.sin(2 * np.pi * np.linspace(0, 0.18, n) * 48)
    mix = 0.5 * drone + 0.15 * hiss + 0.9 * beat
    fade = np.minimum(1, np.minimum(t / 1.5, (total - t) / 2.0))
    mix = (mix * fade) / max(1e-9, np.max(np.abs(mix))) * 0.8
    pcm = (mix * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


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
            total = render_frames(spec, doc["series"], n + 7, tmp)
            soundtrack(total, tmp / "audio.wav", n)
            out = a.out / f"{spec['name']}.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmp / "f%05d.jpg"),
                 "-i", str(tmp / "audio.wav"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high",
                 "-preset", "slow", "-crf", "24", "-maxrate", "6M", "-bufsize", "12M", "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                 "-movflags", "+faststart", "-shortest", str(out)],
                check=True,
            )
            # a still for the post's preview image
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{total - 5.5:.2f}", "-i", str(out),
                            "-frames:v", "1", "-q:v", "3", str(a.out / f"{spec['name']}-thumb.jpg")], check=True)
        print(f"{out}  {out.stat().st_size // 1024} KB  {total:.1f}s")


if __name__ == "__main__":
    main()
