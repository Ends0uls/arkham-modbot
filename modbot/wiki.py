"""Builds the command list from SUMMARY.md and .siteignore. No Discord or network code."""

import difflib
import fnmatch
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlsplit

from .words import key, slugify

RESERVED = ("wiki", "guides")  # ?wiki and ?guides list everything
RESERVED_KEYS = {key(word) for word in RESERVED}
FUZZY_CUTOFF = 0.8

# Title words that say too little to be a command of their own. Some also belong
# to other bots, such as ?level and ?list.
WEAK_WORDS = set("""
    a an and are around at for from how in into is of on or our the to using we what who with you your
    arkham batman modding mods wiki
    adding command commands concepts documentation dynamic explained extra fake getting guides interest
    introduction knights knowledge level list model order representation shade specific started useful wip
""".split())


class InvalidSummary(Exception):
    pass


@dataclass(eq=False)
class Page:
    title: str
    path: str  # relative to Pages/
    url: str
    section: str | None
    prefix: str  # "ak" for Batman: Arkham Knight, "" without a section
    parents: tuple[str, ...]
    name: str = ""  # the command that leads to this page and no other
    label: str = ""  # the title, with its place in the wiki if several pages share it
    extras: list[str] = field(default_factory=list)  # from the overrides page
    phrases: list[str] = field(default_factory=list)

    @property
    def crumb(self) -> str:
        return " › ".join([*([self.section] if self.section else []), *self.parents])


class IgnoreRules:
    """The same rules as IgnoreRules in the wiki's Builder/build.py."""

    def __init__(self, text: str):
        self.rules: list[tuple[str, str]] = []
        for raw in text.splitlines():
            line, mode = raw.strip(), "exclude"
            if not line or line.startswith("#"):
                continue
            if line.lower().startswith("hide:"):
                mode, line = "hide", line[5:].strip()
            elif line.startswith("!"):
                mode, line = "keep", line[1:].strip()
            if line:
                self.rules.append((mode, normalize_path(line)))

    def status(self, path: str) -> str | None:
        parts = path.split("/")
        parents = ["/".join(parts[:i]) for i in range(1, len(parts))]
        result = None
        for mode, pattern in self.rules:
            candidates = parents if pattern.endswith("/") else [path, *parents]
            if any(fnmatch.fnmatchcase(c, pattern.rstrip("/")) for c in candidates):
                result = None if mode == "keep" else mode
        return result


def normalize_path(path: str) -> str:
    path = path.replace("\\", "/").strip()
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def unescape_md(text: str) -> str:
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)


def page_url(base_url: str, path: str) -> str:
    """
    The URL the wiki's builder gives a page (md_path_to_default_html_path and
    public_url_path in build.py): a README.md is its folder, other pages lose .md,
    and there is no slash at the end. site.yml has no influence on URLs.
    """
    p = PurePosixPath(path)
    if p.name.lower() == "readme.md":
        clean = "" if p.parent == PurePosixPath(".") else p.parent.as_posix()
    else:
        clean = p.with_suffix("").as_posix()
    return f"{base_url.rstrip('/')}/{quote(clean.removesuffix('/index'))}"


def section_prefixes(sections: list[str]) -> dict[str, str]:
    """'Batman: Arkham Knight' -> 'ak', 'BmEngine' -> 'bmengine'"""
    short = {}
    for section in sections:
        words = [w for w in slugify(section).split("-") if w not in ("batman", "and", "the", "of")]
        short[section] = "".join(w[0] for w in words if w) if len(words) > 1 else slugify(section)
    counts = Counter(short.values())
    return {s: p if counts[p] == 1 else slugify(s) for s, p in short.items()}


def parse_summary(text: str, ignore: IgnoreRules, base_url: str, skip: str | None = None) -> list[Page]:
    """Follows parse_summary in build.py. Excluded and hidden pages are left out."""
    rows, section = [], None
    for line in text.splitlines():
        heading = re.match(r"^#{1,3}\s+(.+)", line)
        if heading and "](" not in line:
            title = unescape_md(heading[1].strip())
            if slugify(title) not in ("summary", "table-of-contents"):
                section = title
            continue
        if re.match(r"^\s*(\*\s*\*\s*\*|---+|___+)\s*$", line):
            section = None
            continue
        nav = re.match(r"^(\s*)[*+-]\s+\[((?:\\.|[^\]\\])+)\]\((<[^>]+>|[^)\s]+)[^)]*\)", line)
        if nav and not urlsplit(target := nav[3].strip("<>")).scheme:
            rows.append((len(nav[1].expandtabs(4)), unescape_md(nav[2].strip()),
                         normalize_path(unquote(target)), section))

    prefixes = section_prefixes(list(dict.fromkeys(s for *_, s in rows if s)))
    pages: list[Page] = []
    seen: set[str] = set()
    stack: list[tuple[int, str, bool]] = []  # indent, title, hidden
    for indent, title, path, section in rows:
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if path in seen or not path.lower().endswith(".md") or ".." in path.split("/"):
            continue
        seen.add(path)
        status = ignore.status(path)
        if status == "exclude" or path == skip:
            continue
        hidden = status == "hide" or bool(stack and stack[-1][2])
        if not hidden:
            pages.append(Page(title, path, page_url(base_url, path), section,
                              prefixes.get(section, ""), tuple(t for _, t, _ in stack)))
        stack.append((indent, title, hidden))
    return pages


def title_parts(title: str) -> list[str]:
    """'Displacement/Morphs' -> ['Displacement', 'Morphs']. One part if there is nothing to split."""
    parts = [p.strip() for p in re.split(r"[/,()\[\]&:]|\band\b", title)]
    return [p for p in parts if p and any(w not in WEAK_WORDS for w in slugify(p).split("-"))]


class Wiki:
    """
    All pages and the words that lead to them. A word is looked up in this order,
    and the first group that knows it decides. Several pages in that group: all
    of them are returned.

    1. extra commands from the overrides page
    2. page titles
    3. titles with a section or parent page in front: ak-meshes, meshes-rain
    4. parts of a title: 'morphs' for Displacement/Morphs
    5. single key words of a title
    """

    def __init__(self, pages: list[Page] = ()):
        self.pages = list(pages)
        self.warnings: list[str] = []
        self.extras: dict[str, list[Page]] = {}
        self.titles: dict[str, list[Page]] = {}
        self.qualified: dict[str, list[Page]] = {}
        self.parts: dict[str, list[Page]] = {}
        self.keywords: dict[str, list[Page]] = {}
        self._shown: dict[str, str] = {}  # key -> the word as people write it
        self.prefixes = {p.prefix for p in self.pages if p.prefix}

        for page in self.pages:
            slug = self._slug(page)
            self._add(self.titles, slug, page)
            for name in self._qualified_names(page):
                self._add(self.qualified, name, page)
            for part in title_parts(page.title):
                self._add(self.parts, slugify(part), page)
            for word in slug.split("-"):
                if len(word) >= 3 and word not in WEAK_WORDS:
                    self._add(self.keywords, word, page)
                    if len(word) >= 8 and word.endswith("ing"):  # ?install for Installing Mods
                        self._add(self.keywords, word[:-3], page)

        self.assign_names()

    def assign_names(self) -> None:
        """Also needed after adding extras: they can take over a word that was a page's name."""
        titles = Counter(p.title.lower() for p in self.pages)
        for page in self.pages:
            page.name = self._unique_name(page)
            page.label = page.title
            if titles[page.title.lower()] > 1 and page.crumb:
                page.label += f" ({page.crumb})"

    def _add(self, index: dict[str, list[Page]], word: str, page: Page) -> bool:
        k = key(word)
        if not k or k in RESERVED_KEYS:
            return False
        self._shown.setdefault(k, word)
        pages = index.setdefault(k, [])
        if page not in pages:
            pages.append(page)
        return True

    @staticmethod
    def _slug(page: Page) -> str:
        return slugify(page.title) or slugify(page.path.removesuffix(".md"))

    def _qualified_names(self, page: Page) -> list[str]:
        slug = self._slug(page)
        names = [f"{page.prefix}-{slug}"] if page.prefix else []
        names += [f"{parent}-{slug}" for t in reversed(page.parents) if (parent := slugify(t))]
        return names

    def _unique_name(self, page: Page) -> str:
        """The shortest command that leads to only this page."""
        slug = self._slug(page)
        by_path = slugify(page.path.removesuffix(".md").removesuffix("/README"))
        for name in (slug, *self._qualified_names(page), by_path):
            if key(name) not in RESERVED_KEYS and self.lookup(name) == [page]:
                return name
        name, number = by_path, 2
        while self.lookup(name) not in ([], [page]):
            name, number = f"{by_path}-{number}", number + 1
        self._add(self.qualified, name, page)
        return name

    def add_extra(self, word: str, page: Page) -> bool:
        word = slugify(word)
        if not self._add(self.extras, word, page):
            return False
        if word not in page.extras:
            page.extras.append(word)
        return True

    def lookup(self, word: str) -> list[Page]:
        k = key(word)
        if pages := self._find(k, None):
            return pages
        for prefix in self.prefixes:  # ak-<any other command>, among the pages of that section only
            start = key(prefix) + "-"
            if k.startswith(start) and (pages := self._find(k.removeprefix(start), prefix)):
                return pages
        return []

    def _find(self, k: str, prefix: str | None) -> list[Page]:
        for index in (self.extras, self.titles, self.qualified, self.parts, self.keywords):
            if pages := [p for p in index.get(k, ()) if prefix is None or p.prefix == prefix]:
                return pages
        return []

    def suggest(self, word: str) -> str | None:
        """The command that is very close to `word`, if any."""
        word = slugify(word)
        if len(word) < 3:
            return None
        # Both as written and in the singular: typos happen in either.
        known = {w: key(w) for w in RESERVED}
        for index in (self.extras, self.titles, self.qualified, self.parts):
            for k in index:
                known[k] = known[self._shown[k]] = k
        matches = difflib.get_close_matches(word, known, n=1, cutoff=FUZZY_CUTOFF)
        if not matches:
            return None
        k = known[matches[0]]
        if k in RESERVED_KEYS:
            return matches[0]
        pages = self.lookup(k)
        return pages[0].name if len(pages) == 1 else self._shown[k]

    def search(self, text: str, limit: int = 25) -> list[Page]:
        """For autocomplete: best matches first, wiki order within equal matches."""
        text = text.lower().strip().removeprefix("?")
        found = self.lookup(text)

        def rank(page: Page) -> int | None:
            words = (page.title.lower(), page.name, *page.extras)
            if page in found:
                return 0
            if any(w.startswith(text) for w in words):
                return 1
            return 2 if any(text in w for w in words) else None

        ranked = [(r, p) for p in self.pages if (r := rank(p)) is not None]
        ranked.sort(key=lambda pair: pair[0])
        return [page for _, page in ranked[:limit]]
