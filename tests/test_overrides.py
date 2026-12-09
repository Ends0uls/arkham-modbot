import pytest
from conftest import EXAMPLE, make_wiki

from modbot.questions import QuestionMatcher

HEAD = "| Page | Extra commands | Trigger phrases |\n| --- | :-: | --- |\n"


def names(pages):
    return [p.name for p in pages]


def test_example_file():
    wiki = make_wiki(overrides=EXAMPLE)
    assert wiki.warnings == []
    assert names(wiki.lookup("suit")) == names(wiki.lookup("skin")) == ["adding-skins"]
    assert names(wiki.lookup("start")) == ["getting-started"]
    best = QuestionMatcher(wiki).match("Why is my cape clipping through the body?").matches[0]
    assert (best.page.name, best.score) == ("depth-bias", 1.0)


@pytest.mark.parametrize("page", [
    "Adding Skins", "adding skins", "?adding-skins", "`ak-adding-skins`",
    "[x](batman-arkham-knight/adding-skins/README.md)", "[x](batman-arkham-knight/adding-skins/)",
    "[x](/batman-arkham-knight/adding-skins)", '[x](batman-arkham-knight/adding-skins/README.md "mention")',
    "[x](https://wiki.arkhammodding.dev/batman-arkham-knight/adding-skins#config)",
])
def test_ways_to_name_a_page(page):
    wiki = make_wiki(overrides=f"{HEAD}| {page} | `?suit`, New Slot;  | |\n")
    assert wiki.warnings == []
    [found] = wiki.lookup("suits")
    assert found.title == "Adding Skins" and found.extras == ["suit", "new-slot"]


def test_html_table_as_gitbook_writes_it():
    wiki = make_wiki(overrides="""
<table data-full-width="true"><thead><tr><th width="173">Page</th><th>Extra commands</th><th>Trigger phrases</th></tr>
</thead><tbody><tr><td><a href="batman-arkham-knight/audio.md">audio.md</a></td><td>wwise<br>bnk &#x26; wem</td>
<td><p>replace a voice line</p><p>edit bnk</p></td></tr></tbody></table>""")
    assert wiki.warnings == []
    [page] = wiki.lookup("wwise")
    assert page.name == "audio"
    assert page.extras == ["wwise", "bnk-wem"]
    assert page.phrases == ["replace a voice line", "edit bnk"]


def test_bad_rows_are_reported_and_the_rest_kept():
    wiki = make_wiki(overrides=HEAD + "| Nonsense | a | |\n| Rain | b | |\n| Audio | guides, ???, ok | |\n| | c | |\n")
    assert len(wiki.warnings) == 4
    assert "not a page" in wiki.warnings[0]
    assert "meshes-rain, knights-shading-rain" in wiki.warnings[1]
    assert names(wiki.lookup("ok")) == ["audio"]


def test_extra_command_wins_and_names_stay_unique():
    wiki = make_wiki(overrides=HEAD + "| Character Meshes | meshes | |\n")
    assert names(wiki.lookup("mesh")) == ["character-meshes"]
    assert all(wiki.lookup(p.name) == [p] for p in wiki.pages)
    assert next(p for p in wiki.pages if p.title == "Meshes").name == "ak-meshes"


def test_same_extra_command_for_two_pages_lists_both():
    wiki = make_wiki(overrides=HEAD + "| Audio | fx | |\n| VFX | fx | |\n")
    assert names(wiki.lookup("fx")) == ["audio", "vfx"]


def test_page_without_a_table():
    assert make_wiki(overrides="# Nothing here").warnings == ["no table with a 'Page' column found"]


def test_the_overrides_page_is_not_a_command():
    assert not make_wiki("* [A](a.md)\n* [Bot commands](bot-commands.md)", "").lookup("bot-commands")
