"""python3 -m unittest discover -s tests

Unit tests of the generator, then checks on the real posts: nothing of a .md is lost, the HTML is well formed,
every internal link and anchor lands, and docs/ is what build.py makes today."""
import filecmp
import html.parser
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import build  # noqa: E402

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
ATOM = "{http://www.w3.org/2005/Atom}"


class Checker(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.ids, self.links, self.text, self.meta, self.title = [], [], [], [], [], {}, ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if len(a) != len(attrs):
            self.errors.append(f"repeated attribute on <{tag}>")
        if "id" in a:
            self.ids.append(a["id"])
        for key in ("href", "src"):
            if a.get(key):
                self.links.append(a[key])
        if tag == "meta" and ("property" in a or "name" in a):
            self.meta[a.get("property") or a.get("name")] = a.get("content")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"line {self.getpos()[0]}: </{tag}> while {self.stack[-3:]} is open")
        else:
            self.stack.pop()

    def handle_data(self, data):
        self.text.append(data)
        if self.stack and self.stack[-1] == "title":
            self.title += data


def read_file(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def check(path):
    c = Checker()
    with open(path, encoding="utf-8") as f:
        c.feed(f.read())
    c.close()
    return c


def squash(text):
    return re.sub(r"\s+", "", text)


def visible(markdown):
    """A line of Markdown as its reader sees it."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", markdown)
    text = re.sub(r"\\(?=\|)", "", text)
    # Stars mean emphasis outside code spans only.
    parts = text.split("`")
    return squash("".join(p if i % 2 else p.replace("**", "").replace("*", "") for i, p in enumerate(parts)))


def pages(folder):
    return [os.path.join(d, n) for d, _, names in os.walk(folder) for n in names if n.endswith(".html")]


class Parts(unittest.TestCase):
    def test_front_matter(self):
        meta, body = build.front_matter('---\ntitle: A: B\ndate: 2026-01-02\nsummary: "quoted"\n---\n\ntext\n')
        self.assertEqual(meta, {"title": "A: B", "date": "2026-01-02", "summary": "quoted"})
        self.assertEqual(body.strip(), "text")
        for bad in ("no front matter", "---\ntitle: x\n", "---\nnonsense\n---\n"):
            with self.assertRaises(ValueError):
                build.front_matter(bad)

    def test_reading_time(self):
        self.assertEqual(build.reading_minutes(""), 1)
        self.assertEqual(build.reading_minutes("word " * 230), 1)
        self.assertEqual(build.reading_minutes("word " * 231), 2)
        self.assertEqual(build.reading_minutes("漢" * 800), 2)

    def test_anchors(self):
        taken = set()
        self.assertEqual(build.anchor("2.1 The stack at a glance", taken), "2-1-the-stack-at-a-glance")
        self.assertEqual(build.anchor("Status", taken), "status")
        self.assertEqual(build.anchor("Status", taken), "status-2")
        self.assertEqual(build.anchor("?!", taken), "section")

    def test_chart(self):
        body, caption = build.chart("title: T\nmax: 100\nseries: A | B\nRow | 50 | 25\ncaption: C")
        self.assertEqual(caption, "C")
        self.assertIn("* 0.5000)", body)
        self.assertIn("* 0.2500)", body)
        by_name, _ = build.chart("by: series\nseries: A | B\nB | 4\nA | 2")
        self.assertLess(by_name.index("fill s2"), by_name.index("fill s1"))  # colour follows the name


class Site(unittest.TestCase):
    """A two-post site made from scratch."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.tmp.name
        os.makedirs(os.path.join(root, "posts"))
        os.makedirs(os.path.join(root, "static"))
        files = {
            "site.json": '{"title":"B","tagline":"t","url":"https://e.test/b","base":"/b/","author":"Us","language":"en"}',
            "static/style.css": "body{}", "static/logo.svg": "<svg/>",
            "posts/old.md": "---\ntitle: Old <one>\ndate: 2025-01-01\nsummary: s & s\n---\n## A\n\ntext\n",
            "posts/new.md": "---\ntitle: New\ndate: 2026-03-04\nsummary: n\nauthor: Me\n---\n## A\n\n### B\n\n## A\n",
        }
        for name, text in files.items():
            with open(os.path.join(root, name), "w", encoding="utf-8") as f:
                f.write(text)
        cls.out = os.path.join(root, "docs")
        build.build(cls.out, root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, name):
        with open(os.path.join(self.out, name), encoding="utf-8") as f:
            return f.read()

    def test_meta_tags(self):
        page = check(os.path.join(self.out, "old", "index.html"))
        self.assertEqual(page.title, "Old <one> — B")
        self.assertEqual(page.meta["og:title"], "Old <one>")
        self.assertEqual(page.meta["og:description"], "s & s")
        self.assertEqual(page.meta["og:url"], "https://e.test/b/old/")
        self.assertEqual(page.meta["og:type"], "article")
        self.assertEqual(page.meta["twitter:card"], "summary")
        self.assertIn('<link rel="canonical" href="https://e.test/b/old/">', self.read("old/index.html"))
        self.assertEqual(check(os.path.join(self.out, "index.html")).title, "B")

    def test_feed_newest_first(self):
        feed = ET.fromstring(self.read("feed.xml"))
        entries = feed.findall(ATOM + "entry")
        self.assertEqual([e.find(ATOM + "title").text for e in entries], ["New", "Old <one>"])
        self.assertEqual(entries[0].find(ATOM + "id").text, "https://e.test/b/new/")
        self.assertEqual(entries[0].find(f"{ATOM}author/{ATOM}name").text, "Me")
        self.assertEqual(feed.find(ATOM + "updated").text, "2026-03-04T00:00:00Z")

    def test_front_page_and_anchors(self):
        front = self.read("index.html")
        self.assertLess(front.index('href="/b/new/"'), front.index('href="/b/old/"'))
        self.assertIn("1 min read", front)
        post = self.read("new/index.html")
        self.assertIn('<h2 id="a">', post)
        self.assertIn('<h2 id="a-2">', post)
        self.assertIn('<a href="#b">B</a>', post)


    def test_no_web_font_is_asked_for(self):
        for name in ("index.html", "new/index.html", "404.html"):
            page = self.read(name)
            self.assertNotRegex(page, r"@font-face|\.woff|fonts\.googleapis")
        self.assertFalse(os.path.exists(os.path.join(self.out, "static")))


class Published(unittest.TestCase):
    """The real posts and the checked-in docs/."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = os.path.join(cls.tmp.name, "docs")
        cls.posts = build.build(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_light_only(self):
        """No dark theme: a phone in dark mode gets the same page, form controls included."""
        for name in ("index.html", "404.html", os.path.join("starling-office", "index.html")):
            with open(os.path.join(self.out, name), encoding="utf-8") as f:
                page = f.read()
            self.assertIn('<meta name="color-scheme" content="light">', page)
            self.assertIn(":root{color-scheme:light;", page)
            self.assertNotIn("prefers-color-scheme", page)

    def test_nothing_of_the_markdown_is_lost(self):
        for post in self.posts:
            with open(os.path.join(ROOT, "posts", post["slug"] + ".md"), encoding="utf-8") as f:
                lines = build.front_matter(f.read())[1].split("\n")
            shown = squash("".join(check(os.path.join(self.out, post["slug"], "index.html")).text)).replace("#", "")
            open_code = False
            fence, counts = None, {"heading": 0, "table row": 0, "code block": 0, "line": 0}
            for line in lines:
                if line.startswith("```"):
                    fence = None if fence is not None else line[3:].split()[:1]
                    counts["code block"] += fence == []
                    continue
                bare = line.strip()
                if fence is not None:
                    if fence == []:
                        self.assertIn(squash(line).replace("#", ""), shown, line)
                    continue
                if not bare or bare == "---" or re.fullmatch(r"[|:\- ]+", bare):
                    continue
                if bare.startswith("!["):
                    continue
                if bare.startswith("|"):
                    counts["table row"] += 1
                    for cell in re.split(r"(?<!\\)\|", bare.strip("|")):
                        self.assertIn(visible(cell).replace("#", ""), shown, line)
                    continue
                counts["heading" if bare.startswith("#") else "line"] += 1
                text = re.sub(r"^(#+|>|-|\d+\.)\s+", "", bare)
                if open_code:
                    text = "`" + text
                open_code = text.count("`") % 2 == 1
                self.assertIn(visible(text).replace("#", ""), shown, line)
            print(f"\n    {post['slug']}: {counts} all present")

    def test_html_is_well_formed(self):
        for path in pages(self.out):
            page = check(path)
            self.assertEqual(page.errors, [], path)
            self.assertEqual(page.stack, [], f"unclosed in {path}")
            self.assertEqual(sorted(set(page.ids)), sorted(page.ids), f"repeated id in {path}")

    def test_internal_links_and_anchors(self):
        base = "/blog/"
        parsed = {p: check(p) for p in pages(self.out)}
        followed = 0
        for path, page in parsed.items():
            css_urls = re.findall(r'url\("([^"]+)"\)', read_file(path))
            for link in page.links + css_urls:
                if re.match(r"^[a-z]+:", link):
                    continue
                target, _, fragment = link.partition("#")
                if target:
                    self.assertTrue(target.startswith(base), f"{path}: {link} is not under {base}")
                    file = os.path.join(self.out, target[len(base):])
                    if target.endswith("/"):
                        file = os.path.join(file, "index.html")
                    self.assertTrue(os.path.isfile(file), f"{path}: {link} leads nowhere")
                else:
                    file = path
                if fragment:
                    self.assertIn(fragment, parsed[os.path.normpath(file)].ids, f"{path}: no anchor {link}")
                followed += 1
        self.assertGreater(followed, 100)

    def test_nothing_is_fetched_from_elsewhere(self):
        for path in pages(self.out):
            text = read_file(path)
            self.assertEqual(re.findall(r'(?:src="|url\("?)(?:https?:)?//[^"]+', text), [], path)
            self.assertEqual(re.findall(r'<script[^>]+src=|rel="stylesheet"', text), [], path)

    def test_docs_is_current(self):
        def compare(d):
            self.assertEqual(d.left_only + d.right_only, [], f"run python3 build.py: {d.left}")
            _, differ, errors = filecmp.cmpfiles(d.left, d.right, d.common_files, shallow=False)
            self.assertEqual(differ + errors, [], f"run python3 build.py: {d.left}")
            for sub in d.subdirs.values():
                compare(sub)
        compare(filecmp.dircmp(os.path.join(ROOT, "docs"), self.out, ignore=[]))


if __name__ == "__main__":
    unittest.main()
