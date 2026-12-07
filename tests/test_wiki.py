import pytest
from conftest import BASE, SUMMARY, make_wiki

from modbot.wiki import IgnoreRules, InvalidSummary, page_url, section_prefixes
from modbot.words import singular, slugify


def names(pages):
    return [p.name for p in pages]


@pytest.mark.parametrize("title, slug", [
    ("Adding Skins", "adding-skins"), ("Knight's Shading", "knights-shading"), ("R - Map", "r-map"),
    ("UE3/UDK documentation", "ue3-udk-documentation"), ("Level Of Detail (LOD's)", "level-of-detail-lods"),
    ("BM3_V2", "bm3_v2"), ("Café & Bar", "cafe-bar"), ("日本", ""),
])
def test_slugify(title, slug):
    assert slugify(title) == slug


@pytest.mark.parametrize("plural, expected", [
    ("meshes", "mesh"), ("capes", "cape"), ("notifies", "notify"), ("textures", "texture"),
    ("lens", "lens"), ("physics", "physics"), ("bias", "bias"), ("vfx", "vfx"), ("axis", "axis"),
])
def test_singular(plural, expected):
    assert singular(plural) == expected


@pytest.mark.parametrize("path, url", [  # each of these was opened on the live site
    ("README.md", "/"),
    ("discord.md", "/discord"),
    ("getting-started/README.md", "/getting-started"),
    ("batman-arkham-knight/meshes/README.md", "/batman-arkham-knight/meshes"),
    ("batman-arkham-knight/meshes/concepts/rain.md", "/batman-arkham-knight/meshes/concepts/rain"),
])
def test_page_url(path, url):
    assert page_url(BASE, path) == BASE + url


def test_real_summary(wiki):
    assert len(wiki.pages) == 78
    unique = names(wiki.pages)
    assert len(set(unique)) == len(unique)
    for page in wiki.pages:
        assert wiki.lookup(page.name) == [page]
        assert wiki.lookup(f"{page.prefix}-{slugify(page.title)}" if page.prefix else page.name)


@pytest.mark.parametrize("word, expected", [
    ("adding-skins", ["adding-skins"]),
    ("mesh", ["meshes"]), ("meshes", ["meshes"]), ("MESH", ["meshes"]),
    ("ak-meshes", ["meshes"]), ("ak-mesh", ["meshes"]), ("ak-lod", ["level-of-detail-lods"]),
    ("lod", ["level-of-detail-lods"]), ("morphs", ["displacement-morphs"]), ("teeth", ["eyes-lens-teeth"]),
    ("udk", ["ue3-udk-documentation"]), ("install", ["installing-mods"]), ("kneepads", ["armor-physics-kneepads"]),
    ("rain", ["meshes-rain", "knights-shading-rain"]), ("knights-shading-rain", ["knights-shading-rain"]),
    ("skin", ["adding-skins", "skin-showcase"]),
    ("ak-guides", ["ak-guides"]), ("guides", []), ("wiki", []),
    ("textures", []), ("aa-mesh", []), ("ak-", []), ("-", []), ("", []),
    # These belong to other bots
    ("ban", []), ("help", []), ("level", []), ("list", []), ("commands", []), ("play", []),
])
def test_lookup(wiki, word, expected):
    assert names(wiki.lookup(word)) == expected


def test_collision_between_sections(full_wiki):
    assert names(full_wiki.lookup("capes")) == ["ak-capes", "aco-capes"]
    assert names(full_wiki.lookup("aco-capes")) == ["aco-capes"]
    assert names(full_wiki.lookup("ak-cape")) == ["ak-capes"]
    sections = {p.section for p in full_wiki.lookup("microbumps")}
    assert sections == {"Batman: Arkham Knight", "Batman: Arkham City & Origins"}
    label = full_wiki.lookup("aco-head")[0].label
    assert label == "Head (Batman: Arkham City & Origins › Materials › Specific Materials Explained)"


def test_title_beats_a_key_word_of_another_section(full_wiki):
    # "Importing a mesh" (Asylum) contains the word too
    assert [p.title for p in full_wiki.lookup("mesh")] == ["Meshes"]
    assert [p.title for p in full_wiki.lookup("aa-mesh")] == ["Importing a mesh"]


def test_siteignore_on_the_real_summary(wiki, full_wiki):
    assert len(full_wiki.pages) == 99
    hidden = ("batman-arkham-asylum/", "batman-arkham-city-and-origins/", "basics/")
    assert {p.path for p in full_wiki.pages} - {p.path for p in wiki.pages} == {
        p.path for p in full_wiki.pages if p.path.startswith(hidden)}


def test_ignore_rules():
    rules = IgnoreRules("# comment\n\na/\nhide: b/*.md\n!a/keep.md\nc.md\n")
    assert rules.status("a/x/y.md") == "exclude"
    assert rules.status("a/keep.md") is None
    assert rules.status("b/x.md") == "hide"
    assert rules.status("c.md") == "exclude"
    assert rules.status("ab.md") is None


def test_children_of_a_hidden_page_are_hidden():
    wiki = make_wiki("* [A](a.md)\n  * [B](b.md)\n* [C](c.md)", "hide: a.md")
    assert names(wiki.pages) == ["c"]


def test_unusual_summary_lines():
    wiki = make_wiki("* [Web](https://example.com)\n* [Up](../x.md)\n* [Image](x.png)\n* [A \\[1\\]](<my page.md>)\n"
                     "* [A again](<my page.md>)\n* [日本](nihon.md)\nnoise")
    assert [(p.title, p.name, p.url) for p in wiki.pages] == [
        ("A [1]", "a-1", BASE + "/my%20page"), ("日本", "nihon", BASE + "/nihon")]


@pytest.mark.parametrize("text", ["", "# Table of contents", "<html>error</html>"])
def test_unusable_summary(text):
    with pytest.raises(InvalidSummary):
        make_wiki(text)


def test_prefixes():
    assert section_prefixes(["Batman: Arkham Knight", "Batman: Arkham City & Origins", "BmEngine"]) == {
        "Batman: Arkham Knight": "ak", "Batman: Arkham City & Origins": "aco", "BmEngine": "bmengine"}
    assert section_prefixes(["Arkham Knight", "Another King"]) == {
        "Arkham Knight": "arkham-knight", "Another King": "another-king"}


def test_long_prefixes_still_work():
    wiki = make_wiki("## Arkham Knight\n* [Capes](a/capes.md)\n## Another King\n* [Capes](b/capes.md)")
    assert names(wiki.pages) == ["arkham-knight-capes", "another-king-capes"]
    wiki = make_wiki("## Basics\n* [My Editor](a.md)\n## Other\n* [Your Editor](b.md)")
    assert names(wiki.lookup("basics-editor")) == ["my-editor"]


@pytest.mark.parametrize("typed, expected", [
    ("mehses", "meshes"), ("partcles", "particles"), ("lightning", "lighting"), ("guidse", "guides"),
    ("ban", None), ("kick", None), ("mute", None), ("warn", None), ("help", None), ("rank", None), ("play", None),
    ("ping", None), ("purge", None), ("skip", None), ("info", None), ("serverinfo", None), ("me", None),
])
def test_fuzzy(wiki, typed, expected):
    assert wiki.suggest(typed) == expected


def test_search(wiki):
    assert len(wiki.search("")) == 25
    assert wiki.search("mesh")[0].title == "Meshes"
    assert {p.name for p in wiki.search("rain")} >= {"meshes-rain", "knights-shading-rain"}
    assert wiki.search("Adding S")[0].title == "Adding Skins"
    assert wiki.search("zzz") == []


def test_fixture_is_the_real_file():
    assert SUMMARY.startswith("# Table of contents") and "Batman: Arkham Knight" in SUMMARY
