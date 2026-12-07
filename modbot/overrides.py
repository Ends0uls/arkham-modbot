"""
The optional overrides page: a table with the columns Page, Extra commands and
Trigger phrases. GitBook saves a table as Markdown or, once a column has been
resized, as HTML. Both are read.
"""

import html
import posixpath
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from .wiki import IgnoreRules, InvalidSummary, Page, Wiki, parse_summary, unescape_md
from .words import slugify

LINK_RE = re.compile(r"\[((?:\\.|[^\]\\])*)\]\((<[^>]+>|[^)\s]+)[^)]*\)")
MAX_PER_CELL = 50

Cell = tuple[str, str | None]  # text, first link


class _TableReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[Cell]] = []
        self._text: list[str] | None = None
        self._href: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._text, self._href = [], None
        elif self._text is not None:
            if tag == "a" and self._href is None:
                self._href = dict(attrs).get("href")
            elif tag in ("br", "p", "li"):
                self._text.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._text is not None:
            if self.rows:
                self.rows[-1].append(("".join(self._text).strip(), self._href))
            self._text = None

    def handle_data(self, data):
        if self._text is not None:
            self._text.append(data)


def _markdown_cell(raw: str) -> Cell:
    link = LINK_RE.search(raw)
    text = LINK_RE.sub(lambda m: m[1], raw)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    return unescape_md(html.unescape(text)).strip(), link[2].strip("<>") if link else None


def read_rows(text: str) -> list[list[Cell]]:
    text = re.sub(r"^(```|~~~).*?^\1", "", text, flags=re.S | re.M)  # examples in code blocks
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
    text, href = cell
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
    items = (i.strip(" \t`\"“”*") for i in re.split(r"[,;\n]", cell[0]))
    return [i for i in items if i][:MAX_PER_CELL]


def apply_overrides(wiki: Wiki, text: str, source: str) -> None:
    """Problems in single rows are added to wiki.warnings, the other rows still count."""
    columns: dict[str, int] | None = None
    found: list[tuple[Page, list[str], list[str]]] = []
    for row in read_rows(text):
        headers = [c[0].lower().strip("* ") for c in row]
        if headers and headers[0] == "page":
            columns = {h: i for i, h in enumerate(headers)}
            continue
        if columns is None or not row or not (row[0][0] or row[0][1]):
            continue

        def cell(header: str) -> Cell:
            index = columns.get(header, len(row))
            return row[index] if index < len(row) else ("", None)

        label = (row[0][0] or row[0][1])[:60]
        pages = _find_page(wiki, row[0], source)
        if len(pages) != 1:
            names = ", ".join(p.name for p in pages[:5])
            wiki.warnings.append(
                f"{label!r} matches several pages, link the page or use one of: {names}" if pages
                else f"{label!r} is not a page in SUMMARY.md, or it is hidden")
            continue
        found.append((pages[0], _items(cell("extra commands")), _items(cell("trigger phrases"))))

    if columns is None:
        wiki.warnings.append("no table with a 'Page' column found")
    # Added afterwards, so one row cannot change which page the next row means.
    for page, extras, phrases in found:
        for word in extras:
            if not wiki.add_extra(word, page):
                wiki.warnings.append(f"{page.title!r}: {slugify(word) or word[:40]!r} cannot be used as a command")
        page.phrases += phrases


def build_wiki(summary: str, siteignore: str, overrides: str, base_url: str, overrides_path: str) -> Wiki:
    """`overrides_path` is relative to Pages/. Raises InvalidSummary if there are no pages."""
    pages = parse_summary(summary, IgnoreRules(siteignore), base_url, skip=overrides_path)
    if not pages:
        raise InvalidSummary("SUMMARY.md lists no visible pages")
    wiki = Wiki(pages)
    if overrides:
        apply_overrides(wiki, overrides, overrides_path)
        wiki.assign_names()
    return wiki
