#!/usr/bin/env python3
"""build.py — turn posts/*.md into the static blog in docs/.  Python 3 and the vendored mistune, nothing else.

    python3 build.py              # writes docs/
    python3 build.py --out DIR

A post is posts/<slug>.md: front matter between two "---" lines (title, date, author, summary, cover), then
Markdown.  Its pictures and diagrams live in posts/<slug>/.  Three extras beyond plain Markdown:

    ![alt](<slug>/shot.webp "Caption")      alone in its paragraph: a numbered figure
    ```figure <slug>/diagram.html           a numbered figure made of HTML; the block's text is the caption
    ```chart                                a bar chart; see chart() below for the lines it takes
"""
import argparse
import datetime
import html
import json
import math
import os
import re
import shutil
import struct
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "vendor"))
import mistune  # noqa: E402

WORDS_PER_MINUTE = 230
FONTS = [("Regular", "normal", 400), ("Italic", "italic", 400), ("Medium", "normal", 500), ("Bold", "normal", 700)]
esc = html.escape


# -------------------------------------------------------------------------------------------------- the source


def front_matter(source):
    """("---\\nkey: value\\n---\\nbody") -> (dict, body)."""
    lines = source.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ValueError("a post starts with a '---' front matter block")
    meta = {}
    for n in range(1, len(lines)):
        line = lines[n].strip()
        if line == "---":
            return meta, "\n".join(lines[n + 1:])
        if not line or line.startswith("#"):
            continue
        key, colon, value = line.partition(":")
        if not colon:
            raise ValueError(f"front matter line without ':': {line!r}")
        value = value.strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        meta[key.strip().lower()] = value
    raise ValueError("front matter is not closed")


def plain_text(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


def anchor(text, taken):
    """A heading's id: its words joined by hyphens, made unique within the page."""
    base = re.sub(r"[^\w]+", "-", text.lower()).strip("-") or "section"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    taken.add(name)
    return name


def reading_minutes(text):
    cjk = len(re.findall(r"[぀-ヿ㐀-鿿가-힯]", text))
    words = len(re.sub(r"[぀-ヿ㐀-鿿가-힯]", " ", text).split())
    return max(1, math.ceil(words / WORDS_PER_MINUTE + cjk / 400))


def long_date(day):
    d = datetime.date.fromisoformat(day)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def image_size(path):
    """Width and height of a PNG or WebP file, so the page keeps the picture's room before it arrives."""
    with open(path, "rb") as f:
        head = f.read(40)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", head[16:24])
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        kind = head[12:16]
        if kind == b"VP8 ":
            w, h = struct.unpack("<HH", head[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if kind == b"VP8L":
            bits = int.from_bytes(head[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if kind == b"VP8X":
            return int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
    raise ValueError(f"not a PNG or WebP: {path}")


# -------------------------------------------------------------------------------------------------- Markdown


def chart(text):
    """The ```chart block:

        title: Mean score
        max: 100
        series: Starling | LibreOffice 26.2     (colours go to names in this order, in every chart)
        Writer | 93.9 | 48.6                    one group: its label, then a value per series
        Starling | 3354                         or, with "by: series", one bar per series name
        caption: What the numbers are
    """
    options, rows = {}, []
    for line in filter(str.strip, text.split("\n")):
        key = line.split(":", 1)[0].strip()
        if key in ("title", "max", "series", "caption", "by") and ":" in line:
            options[key] = line.split(":", 1)[1].strip()
        else:
            label, *values = [c.strip() for c in line.split("|")]
            rows.append((label, values))
    series = [s.strip() for s in options["series"].split("|")]
    top = float(options.get("max") or max(float(v) for _, vs in rows for v in vs))
    by_series = options.get("by") == "series"

    def bar(which, value, name):
        return (f'<div class="bar"><span class="track"><span class="fill s{which + 1}" '
                f'style="width:calc((100% - 4.2em) * {float(value) / top:.4f})"></span>'
                f'<span class="value">{esc(value)}</span></span>'
                f'<span class="sr">{esc(name)}</span></div>')

    out = [f'<div class="chart"><p class="chart-title">{esc(options.get("title", ""))}</p>']
    if not by_series:
        keys = "".join(f'<li><span class="key s{k + 1}"></span>{esc(s)}</li>' for k, s in enumerate(series))
        out.append(f'<ul class="legend">{keys}</ul>')
    for label, values in rows:
        if by_series:
            bars = "".join(bar(series.index(label), v, label) for v in values)
        else:
            bars = "".join(bar(k, v, series[k]) for k, v in enumerate(values))
        out.append(f'<div class="group"><p class="group-label">{esc(label)}</p>{bars}</div>')
    out.append("</div>")
    return "".join(out), options.get("caption", "")


class Page(mistune.HTMLRenderer):
    def __init__(self, posts_dir, slug, base):
        super().__init__(escape=False)
        self.posts_dir, self.slug, self.base = posts_dir, slug, base
        self.headings, self.taken, self.figures = [], {"top", "contents"}, 0

    def asset(self, url):
        if re.match(r"^([a-z]+:|/|#)", url):
            return url
        return self.base + url

    def heading(self, text, level, **attrs):
        name = anchor(plain_text(text), self.taken)
        self.headings.append((level, name, plain_text(text)))
        return (f'<h{level} id="{name}">{text} <a class="anchor" href="#{name}" '
                f'aria-label="Link to this section">#</a></h{level}>\n')

    def figure(self, body, caption, kind):
        self.figures += 1
        words = mistune.html(caption).strip()[3:-4] if caption else ""
        return (f'<figure class="{kind}">{body}<figcaption><b>Figure {self.figures}.</b> {words}'
                f'</figcaption></figure>\n')

    def image(self, text, url, title=None):
        src = self.asset(url)
        size = ""
        shape = "shot"
        local = os.path.join(self.posts_dir, url)
        if os.path.isfile(local):
            w, h = image_size(local)
            size = f' width="{w}" height="{h}"'
            shape = "shot strip" if w > 4 * h else "shot tall" if h > w else "shot"
        title_attr = f' data-caption="{esc(title)}"' if title else ""
        return (f'<img src="{esc(src)}" alt="{esc(plain_text(text))}"{size} loading="lazy" decoding="async" '
                f'data-shape="{shape}"{title_attr}>')

    def paragraph(self, text):
        m = re.fullmatch(r'<img src="([^"]*)"[^>]*? data-shape="([^"]*)" data-caption="([^"]*)">', text.strip())
        if m:
            img = re.sub(r' data-(shape|caption)="[^"]*"', "", text.strip())
            body = f'<div class="frame"><a href="{m[1]}">{img}</a></div>'
            return self.figure(body, html.unescape(m[3]), m[2])
        return f"<p>{text}</p>\n"

    def block_code(self, code, info=None):
        words = (info or "").split()
        if words[:1] == ["figure"]:
            with open(os.path.join(self.posts_dir, words[1]), encoding="utf-8") as f:
                return self.figure(f.read().strip(), code.strip(), "diagram")
        if words[:1] == ["chart"]:
            body, caption = chart(code)
            return self.figure(body, caption, "graph")
        return f'<pre tabindex="0"><code>{esc(code, quote=False)}</code></pre>\n'


def render_markdown(body, posts_dir, slug, base):
    page = Page(posts_dir, slug, base)
    md = mistune.create_markdown(renderer=page, plugins=["table", "strikethrough", "url"])
    plain_table = md.renderer._BaseRenderer__methods["table"]

    def table(renderer, text):
        inner = plain_table(text)
        columns = len(re.findall(r"<th[ >]", inner.split("</tr>")[0]))
        return f'<div class="table cols-{min(columns, 7)}" tabindex="0">{inner}</div>\n'

    md.renderer.register("table", table)
    return md(body), page.headings


def load_post(path, site):
    slug = os.path.splitext(os.path.basename(path))[0]
    with open(path, encoding="utf-8") as f:
        meta, body = front_matter(f.read())
    for key in ("title", "date", "summary"):
        if not meta.get(key):
            raise ValueError(f"{path}: front matter needs '{key}'")
    datetime.date.fromisoformat(meta["date"])
    content, headings = render_markdown(body, os.path.dirname(path), slug, site["base"])
    # Reading time counts what a person reads: the text, not the diagrams' markup.
    words = plain_text(re.sub(r'<figure class="diagram">.*?</figure>', " ", content, flags=re.S).replace("><", "> <"))
    return dict(meta, slug=slug, author=meta.get("author") or site["author"], content=content,
                headings=headings, minutes=reading_minutes(words))


# -------------------------------------------------------------------------------------------------- pages


def document(site, title, description, path, body, css, kind="website", image=None, extra_head="", klass=""):
    base, url = site["base"], site["url"].rstrip("/")
    canonical = f"{url}/{path}"
    meta = [("og:type", kind), ("og:site_name", site["title"]), ("og:title", title),
            ("og:description", description), ("og:url", canonical)]
    if image:
        meta.append(("og:image", f"{url}/{image}"))
    tags = "".join(f'<meta property="{k}" content="{esc(v)}">\n' for k, v in meta)
    tags += f'<meta name="twitter:card" content="{"summary_large_image" if image else "summary"}">\n'
    tags += f'<meta name="twitter:title" content="{esc(title)}">\n'
    tags += f'<meta name="twitter:description" content="{esc(description)}">\n'
    if image:
        tags += f'<meta name="twitter:image" content="{url}/{image}">\n'
    page_title = site["title"] if not path else f'{title} — {site["title"]}'
    home = ' aria-current="page"' if not path else ""
    return f"""<!doctype html>
<html lang="{site['language']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(page_title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{canonical}">
<link rel="icon" href="{base}favicon.svg" type="image/svg+xml">
<link rel="alternate" type="application/atom+xml" title="{esc(site['title'])}" href="{base}feed.xml">
<meta name="color-scheme" content="light dark">
{tags}{extra_head}<style>
{css}</style>
</head>
<body class="{klass}">
<header class="masthead" id="top"><div class="wrap">
<div class="brand"><p class="name"><a href="{base}">{esc(site['title'])}</a></p><p class="tagline">{esc(site['tagline'])}</p></div>
<nav aria-label="Site"><a href="{base}"{home}>Home</a><a href="{base}feed.xml">Feed</a></nav>
</div></header>
{body}
<footer class="colophon"><div class="wrap">
<p><strong>{esc(site['title'])}</strong> © {datetime.date.fromisoformat(site['latest']).year}</p>
<p class="links"><a href="#top">Back to top</a><a href="{base}feed.xml">Feed</a></p>
</div></footer>
</body>
</html>
"""


def meta_line(post, extra=""):
    return (f'<p class="meta">{extra}<time datetime="{post["date"]}">{long_date(post["date"])}</time>'
            f'<span class="dot" aria-hidden="true">·</span><span>{post["minutes"]} min read</span></p>')


def contents_list(headings):
    items, open_sub = [], False
    for level, name, text in headings:
        if level == 2:
            if open_sub:
                items.append("</ol>")
                open_sub = False
            if items:
                items.append("</li>")
            items.append(f'<li><a href="#{name}">{esc(text)}</a>')
        elif level == 3 and items:
            if not open_sub:
                items.append("<ol>")
                open_sub = True
            items.append(f'<li><a href="#{name}">{esc(text)}</a></li>')
    if not items:
        return ""
    return "<ol>" + "".join(items) + ("</ol>" if open_sub else "") + "</li></ol>"


def post_page(site, post, css):
    base = site["base"]
    toc = contents_list(post["headings"])
    side = phone = script = ""
    if toc:
        side = f'<aside class="side"><nav aria-label="Contents"><p class="label">Contents</p>{toc}</nav></aside>'
        phone = f'<details class="toc" id="contents"><summary>Contents</summary><nav aria-label="Contents">{toc}</nav></details>'
        # Without this the list stays open after a tap and the reader lands below it.  Reading needs no script.
        script = ("<script>var t=document.getElementById('contents');t.addEventListener('click',function(e){"
                  "var a=e.target.closest('a');if(!a)return;e.preventDefault();t.open=false;"
                  "var h=a.getAttribute('href');history.pushState(null,'',h);"
                  "document.getElementById(h.slice(1)).scrollIntoView()});</script>")
    back = f'<a href="{base}">{esc(site["title"])}</a><span class="dot" aria-hidden="true">·</span>'
    body = f"""<main class="wrap post">
{side}
<article>
<header class="post-head">
{meta_line(post, back)}
<h1>{esc(post['title'])}</h1>
<p class="dek">{esc(post['summary'])}</p>
<p class="byline">By {esc(post['author'])}</p>
</header>
{phone}
<div class="prose">
{post['content']}</div>
</article>
</main>
{script}"""
    extra = (f'<meta property="article:published_time" content="{post["date"]}">\n'
             f'<meta property="article:author" content="{esc(post["author"])}">\n'
             f'<meta name="author" content="{esc(post["author"])}">\n')
    return document(site, post["title"], post["summary"], post["slug"] + "/", body, css, "article",
                    post.get("cover"), extra, "article-page")


def index_page(site, posts, css):
    base = site["base"]
    parts = ['<main class="wrap front">', f'<h1 class="sr">{esc(site["title"])}</h1>']
    first, rest = posts[0], posts[1:]
    cover = ""
    if first.get("cover"):
        shown = first.get("cover_small") or first["cover"]
        w, h = image_size(os.path.join(site["posts_dir"], shown))
        cover = (f'<a class="cover" href="{base}{first["slug"]}/" tabindex="-1" aria-hidden="true">'
                 f'<img src="{base}{shown}" width="{w}" height="{h}" alt=""></a>')
    parts.append(f"""<article class="feature">{cover}
<div class="text"><p class="kicker">Latest</p>{meta_line(first)}
<h2><a href="{base}{first['slug']}/">{esc(first['title'])}</a></h2>
<p class="dek">{esc(first['summary'])}</p>
<a class="read" href="{base}{first['slug']}/">Read the post</a></div></article>""")
    if rest:
        parts.append('<section class="older"><p class="label">Earlier posts</p>')
        for p in rest:
            parts.append(f'<article class="item"><div class="text">{meta_line(p)}<h3><a href="{base}{p["slug"]}/">'
                         f'{esc(p["title"])}</a></h3><p class="abstract">{esc(p["summary"])}</p></div></article>')
        parts.append("</section>")
    parts.append("</main>")
    return document(site, site["title"], site["tagline"], "", "\n".join(parts), css, image=first.get("cover"))


def feed(site, posts):
    url = site["url"].rstrip("/")
    x = lambda s: html.escape(s, quote=True)
    out = ['<?xml version="1.0" encoding="utf-8"?>',
           f'<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="{site["language"]}">',
           f'  <title>{x(site["title"])}</title>', f'  <subtitle>{x(site["tagline"])}</subtitle>',
           f'  <id>{url}/</id>', f'  <link href="{url}/"/>', f'  <link rel="self" href="{url}/feed.xml"/>',
           f'  <updated>{posts[0]["date"]}T00:00:00Z</updated>']
    for p in posts:
        link = f'{url}/{p["slug"]}/'
        out += ["  <entry>", f'    <title>{x(p["title"])}</title>', f'    <id>{link}</id>',
                f'    <link href="{link}"/>', f'    <published>{p["date"]}T00:00:00Z</published>',
                f'    <updated>{p["date"]}T00:00:00Z</updated>',
                f'    <author><name>{x(p["author"])}</name></author>',
                f'    <summary>{x(p["summary"])}</summary>', "  </entry>"]
    out.append("</feed>")
    return "\n".join(out) + "\n"


def stylesheet(site):
    faces = "".join(f'@font-face{{font-family:"Libre Franklin";font-style:{style};font-weight:{weight};'
                    f'font-display:swap;src:url("{site["base"]}static/fonts/LibreFranklin-{name}.woff2") '
                    f'format("woff2")}}\n' for name, style, weight in FONTS)
    with open(os.path.join(ROOT, "static", "style.css"), encoding="utf-8") as f:
        css = f.read()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return faces + "\n".join(l.strip() for l in css.split("\n") if l.strip()) + "\n"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def build(out, root=ROOT):
    with open(os.path.join(root, "site.json"), encoding="utf-8") as f:
        site = json.load(f)
    posts_dir = os.path.join(root, "posts")
    posts = [load_post(os.path.join(posts_dir, n), site) for n in sorted(os.listdir(posts_dir)) if n.endswith(".md")]
    if not posts:
        raise ValueError("no posts")
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    site.update(posts_dir=posts_dir, latest=posts[0]["date"])
    css = stylesheet(site)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    for p in posts:
        assets = os.path.join(posts_dir, p["slug"])
        if os.path.isdir(assets):
            # The .html files are diagrams already placed in the page.
            shutil.copytree(assets, os.path.join(out, p["slug"]), ignore=shutil.ignore_patterns("*.html"))
        write(os.path.join(out, p["slug"], "index.html"), post_page(site, p, css))
    write(os.path.join(out, "index.html"), index_page(site, posts, css))
    write(os.path.join(out, "feed.xml"), feed(site, posts))
    missing = (f'<main class="wrap front"><h1>Page not found</h1><p><a href="{site["base"]}">'
               f'Go to the front page</a></p></main>')
    write(os.path.join(out, "404.html"), document(site, "Page not found", site["tagline"], "404.html", missing, css))
    shutil.copytree(os.path.join(root, "static", "fonts"), os.path.join(out, "static", "fonts"))
    shutil.copy(os.path.join(root, "static", "favicon.svg"), os.path.join(out, "favicon.svg"))
    write(os.path.join(out, ".nojekyll"), "")
    return posts


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "docs"))
    for p in build(ap.parse_args().out):
        print(f'{p["slug"]}: {p["minutes"]} min read, {len(p["headings"])} headings')
