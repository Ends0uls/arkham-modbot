from pathlib import Path

import pytest

from modbot.overrides import build_wiki

ROOT = Path(__file__).parent
SUMMARY = (ROOT / "fixtures" / "SUMMARY.md").read_text(encoding="utf-8")  # real copy from 2026-12-06
SITEIGNORE = (ROOT / "fixtures" / "siteignore.txt").read_text(encoding="utf-8")
DLC_PAGE = (ROOT / "fixtures" / "list-of-dlc-folders.md").read_text(encoding="utf-8")  # 2026-12-09
EXAMPLE = (ROOT.parent / "examples" / "bot-commands.md").read_text(encoding="utf-8")
BASE = "https://wiki.arkhammodding.dev"


def make_wiki(summary=SUMMARY, siteignore=SITEIGNORE, overrides=""):
    return build_wiki(summary, siteignore, overrides, BASE, "bot-commands.md")


@pytest.fixture
def wiki():
    return make_wiki()


@pytest.fixture
def full_wiki():
    # no .siteignore, so Asylum and City/Origins are in
    return make_wiki(siteignore="")
