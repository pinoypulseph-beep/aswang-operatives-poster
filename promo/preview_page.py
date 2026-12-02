"""Build a self-contained HTML preview of queued posts: card + Instagram + Facebook text.

Usage: python preview_page.py POSTS_YML CONTENT_DIR OUT_HTML [--prefix w1-] [--title "Week 1"]
"""
import argparse
import base64
import html
import re
from datetime import datetime
from pathlib import Path

import yaml


def fmt(text: str) -> str:
    t = html.escape(text.strip(), quote=False)
    t = re.sub(r"(\[[A-Z ]+\])", r"<mark>\1</mark>", t)
    t = re.sub(r"(?<![\w&])(#\w+)", r'<span class="tag">\1</span>', t)
    return t.replace("\n", "<br>")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("posts", type=Path)
    ap.add_argument("content", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--prefix", default="")
    ap.add_argument("--title", default="Draft posts")
    ap.add_argument("--from", dest="start", default="", help="only posts at or after YYYY-MM-DD")
    ap.add_argument("--to", dest="end", default="", help="only posts before YYYY-MM-DD")
    a = ap.parse_args()

    posts = [p for p in yaml.safe_load(a.posts.read_text())["posts"] if p["id"].startswith(a.prefix)]
    posts = [p for p in posts if (not a.start or p["at"] >= a.start) and (not a.end or p["at"] < a.end)]
    posts.sort(key=lambda p: p["at"])
    items = []
    for p in posts:
        img = base64.b64encode((a.content / p["image"]).read_bytes()).decode() if p.get("image") else ""
        when = datetime.strptime(p["at"], "%Y-%m-%d %H:%M").strftime("%a %b %-d · %-I:%M %p")
        fb = p.get("overrides", {}).get("facebook", {}).get("text", p.get("text", ""))
        ig_skip = p.get("overrides", {}).get("instagram", {}).get("skip")
        ig = "<em>Not posted to Instagram</em>" if ig_skip else fmt(p.get("text", ""))
        image = f'<img src="data:image/jpeg;base64,{img}" alt="{html.escape(p.get("alt", ""))}">' if img else "<div></div>"
        items.append(f"""
<article>
  <div class="meta"><span class="when">{when}</span><span class="id">{html.escape(p['id'])}</span></div>
  <div class="row">{image}
    <div class="caps">
      <section><h3>Instagram</h3><p>{ig}</p></section>
      <section><h3>Facebook</h3><p>{fmt(fb)}</p></section>
    </div>
  </div>
</article>""")

    a.out.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(a.title)}</title>
<style>
:root{{--bg:#f6f4ef;--card:#fff;--ink:#1d1d1b;--dim:#6b675f;--line:#e4e0d6;--accent:#c4562a;--mark:#fde68a}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111312;--card:#1a1d1b;--ink:#ece6d8;--dim:#9a958a;--line:#2b2f2c;--accent:#e07a45;--mark:#5c4a12}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,system-ui,Segoe UI,Roboto,sans-serif}}
header,main{{max-width:1100px;margin:0 auto;padding:0 16px}}
header{{padding-top:32px}} h1{{margin:0 0 4px;font-size:26px}} header p{{margin:0 0 24px;color:var(--dim)}}
article{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin-bottom:22px}}
.meta{{display:flex;justify-content:space-between;gap:12px;margin-bottom:12px;font-size:13px}}
.when{{font-weight:600;color:var(--accent)}} .id{{color:var(--dim);font-family:ui-monospace,monospace}}
.row{{display:grid;grid-template-columns:minmax(0,340px) 1fr;gap:20px}}
img{{width:100%;border-radius:8px;display:block}}
.caps{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
h3{{margin:0 0 6px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim)}}
section p{{margin:0;font-size:14px}}
.tag{{color:var(--accent)}} mark{{background:var(--mark);color:inherit;padding:0 3px;border-radius:3px}}
@media (max-width:820px){{.row,.caps{{grid-template-columns:1fr}} img{{max-width:420px}}}}
</style></head><body>
<header><h1>{html.escape(a.title)}</h1>
<p>Highlighted text is a placeholder to fill in. Nothing posts until the draft flag is removed.</p></header>
<main>{''.join(items)}</main></body></html>""")
    print(a.out)


if __name__ == "__main__":
    main()
