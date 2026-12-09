import pytest
from conftest import DLC_PAGE

from modbot.dlc import DlcList, dlc_pages, parse_dlc


@pytest.fixture
def dlc(wiki):
    return DlcList("Batman: Arkham Knight", dlc_pages(wiki)["ak"], parse_dlc(DLC_PAGE))


def names(found):
    return [d.name for d in found]


def test_the_table_page_is_used_not_the_draft(wiki):
    assert {p: page.title for p, page in dlc_pages(wiki).items()} == {"ak": "List of DLC folders"}


def test_every_row_is_read(dlc):
    assert len(dlc.items) == 41
    assert all(d.number.isdigit() for d in dlc.items)


@pytest.mark.parametrize("number, name", [
    ("401630", "Catwoman's Revenge"),
    ("367480", "Season Pass"),
    ("401627", "Original Arkham Batman Skin"),
    ("401638", "Unknown (Chicken)"),
    ("336880", "Unknown (Aardvark)"),
    ("313100", "Harley Quinn Story Pack"),
])
def test_number_to_name(dlc, number, name):
    assert names(dlc.find(number)) == [name]


@pytest.mark.parametrize("text, number", [
    ("catwoman", "401630"),
    ("Catwoman's Revenge", "401630"),
    ("red hood", "313101"),
    ("season pass", "367480"),
    ("Arkham Knight - Season Pass", "367480"),
    ("crime fighter #6", "415650"),
    ("catwomen revenge", "401630"),
])
def test_name_to_number(dlc, text, number):
    assert [d.number for d in dlc.find(text)] == [number]


def test_several_matches(dlc):
    assert len(dlc.find("crime fighter")) == 6
    assert len(dlc.find("batmobile")) == 10  # capped


def test_partial_number(dlc):
    assert {d.number for d in dlc.find("31310")} == {"313100", "313101", "313102"}


@pytest.mark.parametrize("text", ["999999", "zzzz qqqq", "", "!!!"])
def test_nothing_found(dlc, text):
    assert dlc.find(text) == []


def test_html_table():
    html = ('<table><tr><th>AppID</th><th>Name</th></tr>'
            '<tr><td><a href="https://steamdb.info/app/1/">1</a></td><td>Thing <em>(Batman™: Arkham Knight - Thing)</em></td></tr>'
            '</table>')
    assert [(d.number, d.name) for d in parse_dlc(html)] == [("1", "Thing")]
