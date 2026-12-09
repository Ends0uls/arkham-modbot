# /dlc reads the wiki's "List of DLC folders" pages, one per game section.

import difflib
import re
from dataclasses import dataclass

from .overrides import read_rows
from .wiki import Page, Wiki
from .words import slugify

ALL = ("", "all", "list", "*")
MAX_RESULTS = 10


@dataclass(frozen=True)
class Dlc:
    number: str
    name: str
    search: str  # every name it goes by, normalized


@dataclass(frozen=True)
class DlcList:
    game: str  # "Batman: Arkham Knight"
    page: Page
    items: list[Dlc]

    def find(self, text: str) -> list[Dlc]:
        text = text.strip()
        if text.isdigit():
            if exact := [d for d in self.items if d.number == text]:
                return exact
            return [d for d in self.items if d.number.startswith(text)][:MAX_RESULTS]
        words = _normalize(text).split()
        if not words:
            return []
        found = [d for d in self.items if all(w in d.search for w in words)]
        if not found:
            names = {_normalize(d.name): d for d in self.items}
            found = [names[n] for n in difflib.get_close_matches(_normalize(text), names, MAX_RESULTS, 0.6)]
        return found[:MAX_RESULTS]


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9#]+", " ", text.lower().replace("™", "")).split())


def _clean(name: str) -> str:
    return re.sub(r"^batman:? arkham \w+\s*-\s*", "", name.replace("™", ""), flags=re.I).strip()


def parse_dlc(text: str) -> list[Dlc]:
    found: dict[str, Dlc] = {}
    for row in read_rows(text):
        if len(row) < 2 or not row[0].text.isdigit() or not row[1].text:
            continue
        # "Red Hood Story Pack _(Batman™: Arkham Knight - Red Hood Story Pack)_"
        name, alias = re.match(r"^(.*?)\s*(?:_?\((.*)\)_?)?$", row[1].text, re.S).groups()
        if name.lower().startswith("steamdb unknown app"):
            # "SteamDB Unknown App 401638 _([RST] Chicken (401638) Depot)_"
            codename = re.sub(r"\[.*?\]|\(\d+\)|\bdepot\b", " ", alias or "", flags=re.I)
            name = f"Unknown ({' '.join(codename.split())})" if codename.strip() else "Unknown"
        name = _clean(name)
        number = row[0].text
        found.setdefault(number, Dlc(number, name, _normalize(f"{name} {_clean(alias or '')}")))
    return list(found.values())


def dlc_pages(wiki: Wiki) -> dict[str, Page]:
    # first "List of DLC folders..." page per section; drafts without a table get dropped later
    pages: dict[str, list[Page]] = {}
    for page in wiki.pages:
        if slugify(page.title).startswith("list-of-dlc") and page.prefix:
            pages.setdefault(page.prefix, []).append(page)
    return {prefix: min(found, key=lambda p: len(p.title)) for prefix, found in pages.items()}
