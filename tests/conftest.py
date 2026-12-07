from pathlib import Path

import pytest

from modbot.overrides import build_wiki

ROOT = Path(__file__).parent
SUMMARY = (ROOT / "fixtures" / "SUMMARY.md").read_text(encoding="utf-8")  # the real one, 2026-12-06
SITEIGNORE = (ROOT / "fixtures" / "siteignore.txt").read_text(encoding="utf-8")
EXAMPLE = (ROOT.parent / "examples" / "bot-commands.md").read_text(encoding="utf-8")
BASE = "https://wiki.arkhammodding.dev"


def make_wiki(summary=SUMMARY, siteignore=SITEIGNORE, overrides=""):
    return build_wiki(summary, siteignore, overrides, BASE, "bot-commands.md")


@pytest.fixture
def wiki():
    return make_wiki()


@pytest.fixture
def full_wiki():
    """Without .siteignore, so with the Asylum and City & Origins sections."""
    return make_wiki(siteignore="")
