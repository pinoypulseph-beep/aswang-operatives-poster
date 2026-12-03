# Promo cards

Generates the 1080×1350 image cards used in `content/posts.yml`. They're JPGs in
Instagram's 4:5 shape, styled to match the Aswang Operatives cover.

```bash
pip install -r requirements.txt
python promo/make_cards.py promo/cards.yml content/media          # all cards
python promo/make_cards.py promo/cards.yml content/media --only w2-1-balete
```

Card types in `cards.yml`:

- `cover`: the book cover with two lines of text under it
- `hook`: a big headline with a short paragraph
- `quote`: a quote with a chapter label and the speaker
- `dossier`: a "personnel file" for a character (use `REDACTED` to black out a field)

To preview a batch of drafts the way they'll look on each platform:

```bash
python promo/preview_page.py content/posts.yml content preview.html --prefix w1- --title "Week 1"
```

Fonts: EB Garamond, Oswald and JetBrains Mono, all under the SIL Open Font
License (see `fonts/OFL-*.txt`). `brand/` holds the cover and the logo cut from it.

## Reels

```bash
python promo/make_reel.py promo/reels.yml content/media          # all reels
python promo/make_reel.py promo/reels.yml content/media --only f04-lana
```

Each reel is a 1080x1920 MP4 (10 to 16 seconds) with a generated drone-and-heartbeat
soundtrack, plus a `NAME.json` with its length and a good cover frame (`thumb_ms`).
Types in `reels.yml`: `quote` (use `\n` for dialogue), `hook` (headline + paragraph)
and `cover`. In `content/posts.yml`, a post with `video:` is posted as a Reel.

To check a Reel uploads correctly without publishing it, run the Autopost workflow
with the `test-video` mode.
