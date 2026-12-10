# GitBook saves tables as markdown until someone resizes a column, then it's HTML. So we parse both.

import html
import posixpath
import re
from html.parser import HTMLParser
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from .wiki import Collection, IgnoreRules, InvalidSummary, Page, Wiki, parse_summary, unescape_md
from .words import slugify

LINK_RE = re.compile(r"\[((?:\\.|[^\]\\])*)\]\((<[^>]+>|[^)\s]+)[^)]*\)")
MAX_PER_CELL = 50



class Cell(NamedTuple):
    text: str
    href: str | None = None  # first link
    links: tuple[tuple[str, str], ...] = ()  # (text, href) of every link


EMPTY = Cell("")


class _TableReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[Cell]] = []
        self._text: list[str] | None = None
        self._links: list[list[str]] = []
        self._in_link = False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._text, self._links = [], []
        elif self._text is not None:
            if tag == "a" and (href := dict(attrs).get("href")):
                self._links.append(["", href])
                self._in_link = True
            elif tag in ("br", "p", "li"):
                self._text.append("\n")

    def handle_endtag(self, tag):
        if tag == "a":
            self._in_link = False
        elif tag in ("td", "th") and self._text is not None:
            if self.rows:
                links = tuple((text.strip(), href) for text, href in self._links)
                self.rows[-1].append(Cell("".join(self._text).strip(), links[0][1] if links else None, links))
            self._text = None

    def handle_data(self, data):
        if self._text is not None:
            self._text.append(data)
            if self._in_link and self._links:
                self._links[-1][0] += data


def _markdown_cell(raw: str) -> Cell:
    def clean(text: str) -> str:
        text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
        return unescape_md(html.unescape(text)).strip()

    links = tuple((clean(m[1]), m[2].strip("<>")) for m in LINK_RE.finditer(raw))
    return Cell(clean(LINK_RE.sub(lambda m: m[1], raw)), links[0][1] if links else None, links)


def read_rows(text: str) -> list[list[Cell]]:
    text = re.sub(r"^(```|~~~).*?^\1", "", text, flags=re.S | re.M)  # skip code blocks
    rows = []
    for table in re.findall(r"<table.*?</table>", text, re.S | re.I):
        reader = _TableReader()
        reader.feed(table)
        rows += reader.rows
    for line in re.sub(r"<table.*?</table>", "", text, flags=re.S | re.I).splitlines():
        line = line.strip()
        if "|" not in line or re.fullmatch(r"[\s|:-]+", line):
            continue
        cells = re.split(r"(?<!\\)\|", line.removeprefix("|").removesuffix("|"))
        rows.append([_markdown_cell(c) for c in cells])
    return rows


def _find_page(wiki: Wiki, cell: Cell, source: str) -> list[Page]:
    text, href, _ = cell
    if href:
        parts = urlsplit(href)
        if parts.scheme:
            url = href.partition("#")[0].rstrip("/")
            return [p for p in wiki.pages if p.url.rstrip("/") == url]
        raw = unquote(parts.path)
        base = "" if raw.startswith("/") else posixpath.dirname(source)
        path = posixpath.normpath(posixpath.join(base, raw.lstrip("/")))
        wanted = {path, f"{path}.md", posixpath.normpath(f"{path}/README.md")}
        return [p for p in wiki.pages if p.path in wanted]
    text = text.strip("`? ")
    return [p for p in wiki.pages if p.title.lower() == text.lower()] or wiki.lookup(text)


def _items(cell: Cell) -> list[str]:
    items = (i.strip(" \t`\"“”*") for i in re.split(r"[,;\n]", cell.text))
    return [i for i in items if i][:MAX_PER_CELL]


def _collection_pages(wiki: Wiki, cell: Cell, source: str, label: str) -> list[Page]:
    # links if there are any, otherwise page titles or commands separated by commas
    items = [Cell(t, h) for t, h in cell.links] or [Cell(t) for t in _items(cell)]
    pages: list[Page] = []
    for item in items:
        found = _find_page(wiki, item, source)
        if not found:
            wiki.warnings.append(f"collection {label!r}: {(item.text or item.href or '')[:60]!r} is not a page")
        pages += [p for p in found if p not in pages]
    return pages


def apply_overrides(wiki: Wiki, text: str, source: str) -> None:
    # one table per kind, told apart by the first header: "Page" or "Collection"
    columns: dict[str, int] | None = None
    kind = ""
    found: list[tuple[Page, list[str], list[str]]] = []
    collections: list[tuple[str, Cell, Cell, Cell]] = []
    for row in read_rows(text):
        headers = [c.text.lower().strip("* ") for c in row]
        if headers and headers[0] in ("page", "collection"):
            columns, kind = {h: i for i, h in enumerate(headers)}, headers[0]
            continue
        if columns is None or not row or not (row[0].text or row[0].href):
            continue

        def cell(header: str) -> Cell:
            index = columns.get(header, len(row))
            return row[index] if index < len(row) else EMPTY

        label = (row[0].text or row[0].href)[:60]
        if kind == "collection":
            collections.append((label, cell("pages"), cell("title"), cell("description"), cell("section")))
            continue
        pages = _find_page(wiki, row[0], source)
        if len(pages) != 1:
            names = ", ".join(p.name for p in pages[:5])
            wiki.warnings.append(
                f"{label!r} matches several pages, link the page or use one of: {names}" if pages
                else f"{label!r} is not a page in SUMMARY.md, or it is hidden")
            continue
        found.append((pages[0], _items(cell("extra commands")), _items(cell("trigger phrases"))))

    if columns is None:
        wiki.warnings.append("no table with a 'Page' or 'Collection' column found")
    # separate pass, otherwise a new extra could change what a later row resolves to
    for page, extras, phrases in found:
        for word in extras:
            if not wiki.add_extra(word, page):
                wiki.warnings.append(f"{page.title!r}: {slugify(word) or word[:40]!r} cannot be used as a command")
        page.phrases += phrases
    resolved = [(label, _collection_pages(wiki, pages, source, label), title, description, section)
                for label, pages, title, description, section in collections]
    for label, pages, title, description, section in resolved:
        if not pages:
            wiki.warnings.append(f"collection {label!r} has no pages")
            continue
        # no Section column: wherever its pages are, General if they're all over the place
        sections = {p.section for p in pages}
        home = wiki.section_of(section.text) if section.text else (sections.pop() if len(sections) == 1 else None)
        if home is False:
            wiki.warnings.append(f"collection {label!r}: there is no section {section.text[:60]!r}")
            home = None
        if not wiki.add_collection(Collection(slugify(label), pages, title.text[:200], description.text[:1000], home)):
            wiki.warnings.append(f"collection {label!r} cannot be used as a command")


def build_wiki(summary: str, siteignore: str, overrides: str, base_url: str, overrides_path: str) -> Wiki:
    # overrides_path is relative to Pages/ here
    pages = parse_summary(summary, IgnoreRules(siteignore), base_url, skip=overrides_path)
    if not pages:
        raise InvalidSummary("SUMMARY.md lists no visible pages")
    wiki = Wiki(pages)
    if overrides:
        apply_overrides(wiki, overrides, overrides_path)
        wiki.assign_names()
    return wiki
