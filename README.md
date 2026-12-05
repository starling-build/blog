# Starling blog

A plain static blog, to be served at https://starling-build.github.io/blog/.
No web app, no wasm, and no JavaScript needed to read.

## Add a post

1. Write `posts/<slug>.md` with this front matter:

       ---
       title: The title
       date: 2026-12-01
       author: The Starling team
       summary: One or two sentences for the front page and the feed.
       cover: <slug>/cover.png          (optional, used for link previews)
       cover_small: <slug>/cover.webp   (optional, used on the front page)
       ---

2. Put its pictures and diagrams in `posts/<slug>/`.
3. Run `python3 build.py`, then commit the post and `docs/`.

Markdown extras:

- `![alt](<slug>/picture.webp "Caption")` on its own line: a numbered figure.
- ```` ```figure <slug>/diagram.html ```` : a diagram made of HTML boxes.
- ```` ```chart ```` : bar chart (title, max, series, caption, then
  `label | value | value` rows).

## Layout

- `build.py` the generator (Python 3; `vendor/mistune` is the only library)
- `site.json` the blog's name, address and tagline
- `static/` the style sheet (the look of office.starling.build; system fonts, no web fonts) and the Starling logo
- `posts/` the sources
- `docs/` the built site, which is what gets served
- `tests/` and `tools/`

## Check

    python3 -m unittest discover -s tests
    python3 tools/serve.py 8000      # http://127.0.0.1:8000/blog/

Screenshots and timing on a throttled phone (Node 22 and Chromium; set
`CHROME`, and `TMPDIR` to a folder Chromium may write):

    node tools/browse.mjs shots <folder> http://127.0.0.1:8000/blog/
    node tools/browse.mjs time http://127.0.0.1:8000/blog/

## Publishing

GitHub Pages serves `docs/` on `main` (Settings → Pages: deploy from a branch,
`main`, `/docs`). Build, commit `docs/` with the post, and push `main`.
