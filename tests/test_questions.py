import pytest
from conftest import make_wiki

from modbot.questions import MAX_SUGGESTIONS, QuestionMatcher, pick, tokens
from modbot.synonyms import BOOST, BOOSTS, SYNONYMS

THRESHOLD = 0.65  # default


def suggestions(wiki, text):
    question = QuestionMatcher(wiki).match(text)
    return [m.page.name for m in pick(question.matches, THRESHOLD)] if question and not question.skip else []


@pytest.mark.parametrize("question, page", [
    ("How do I make a new suit slot?", "adding-skins"),
    ("how to make a new suit slot", "adding-skins"),
    ("how do I add an outfit slot", "adding-skins"),
    ("how do i add a new skin to arkham knight", "adding-skins"),
    ("how to make a custom costume", "adding-skins"),
    ("How do I install mods?", "installing-mods"),
    ("Hey, I'm new here. I love these games! How do I get started with modding?", "getting-started"),
    ("can someone explain how LODs work", "level-of-detail-lods"),
    ("What is depth bias?", "depth-bias"),
    ("What’s a mask map?", "mask-map"),
    ("what does anisotropy mean", "anisotropy"),
    ("how to import custom sounds", "audio"),
    ("is there a tutorial on particles?", "particles"),
    ("How do I change the showcase pose?", "showcase-pose"),
    ("Does anyone know how bone controllers work?", "bone-controllers"),
    ("how do fresnel ramps work?", "fresnel-colour-ramps"),
    ("where can I find the UDK documentation", "ue3-udk-documentation"),
    ("How do I open the console?", "console-commands"),
    ("How can I swap a 3D model?", "meshes"),
    ("which dlc folder is the 2008 skin in?", "list-of-dlc-folders"),
    ("need help with facial expressions", "facial-expressions"),
])
def test_true_positives(wiki, question, page):
    found = suggestions(wiki, question)
    assert page in found
    assert len(found) <= MAX_SUGGESTIONS


@pytest.mark.parametrize("text", [
    # not asking for help
    "lol nice suit", "nice mesh!", "I added a new suit slot today", "did you see the new suit?", "can you see my new skin?",
    "what do you think of my mesh?", "What are the new skins like?", "Is the rain better in Origins?",
    "lighting looks great, how did you do that?", "Adding Skins",
    # about the game
    "What's the best skin in the game?", "How do I unlock the 2008 suit?", "Where can I buy the new skin?",
    "How do I beat the Arkham Knight boss?", "How do I install the game?", "What is your favourite batmobile?",
    "Where can I watch the movie with the new suit?",
    # chatter
    "How are you doing?", "What time is it?", "how does it work", "What are you working on?", "How can I join the team?",
    "Can I post my art here?", "How do I change my name in this server?", "how do I get the modder role",
    "how do I record gameplay with audio on obs", "how do I fix my controller", "???", "",
    # no page for this (yet)
    "how do I replace textures?",
    # inside code/links
    "how do I fix `audio`?", "how do I open https://example.com/audio ?",
])
def test_false_positives(wiki, text):
    assert suggestions(wiki, text) == []


def test_both_rain_pages_are_suggested(wiki):
    assert suggestions(wiki, "How does rain work?") == ["meshes-rain", "knights-shading-rain"]


def test_the_game_in_the_question_counts(wiki, full_wiki):
    assert suggestions(wiki, "How do I add skins in Arkham City?") == []
    assert suggestions(full_wiki, "How do capes work?") == ["ak-capes", "aco-capes"]
    assert suggestions(full_wiki, "How do capes work in Arkham Origins?") == ["aco-capes"]
    assert suggestions(full_wiki, "How do capes work in AK?") == ["ak-capes"]


def test_trigger_phrase():
    question = "How do I give Nightwing a sword?"
    table = "| Page | Trigger phrases |\n|---|---|\n| Extra Meshes in Hand | give nightwing a sword |"
    assert suggestions(make_wiki(), question) == []
    assert suggestions(make_wiki(overrides=table), question) == ["extra-meshes-in-hand"]


def test_pick_limits(wiki):
    matches = QuestionMatcher(wiki).match("how do I make materials glow").matches
    assert len(matches) > 3 and len(pick(matches, 0.1)) <= MAX_SUGGESTIONS
    assert pick(matches, 1.0) == [] and pick([], 0.5) == []


def test_long_input_is_fast(wiki):
    QuestionMatcher(wiki).match("how do I " + "which what is anyone " * 2000)


def test_suit_slot_scores(wiki):
    matcher = QuestionMatcher(wiki)
    top = matcher.match("how to make a new suit slot").matches[0]
    assert top.page.name == "adding-skins" and top.score >= THRESHOLD
    assert matcher.match("lol nice suit") is None


@pytest.mark.parametrize("group", SYNONYMS, ids=lambda g: g[0])
def test_synonyms_are_one_word(group):
    assert len({tokens(word) for word in group}) == 1
    assert tokens(group[0])


def test_synonym_groups_dont_overlap():
    words = [w for group in SYNONYMS for w in group]
    assert len(words) == len(set(words))


def test_synonyms_apply_to_titles():
    wiki = make_wiki("* [Tex Importing](a.md)\n* [Outfits](b.md)", "")
    assert suggestions(wiki, "how do I import a texture?") == ["tex-importing"]
    assert suggestions(wiki, "how do I make a suit?") == ["outfits"]


def test_slot_is_its_own_word_and_boosts_skin_pages(wiki):
    assert tokens("slot") != tokens("skin")
    assert "slot" in BOOSTS
    scores = {m.page.name: m.score for m in QuestionMatcher(wiki).match("how do I add a slot?").matches}
    assert scores == {"adding-skins": BOOST, "skin-showcase": BOOST}  # not enough on its own


def test_extra_commands_count_as_titles():
    table = "| Page | Extra commands |\n|---|---|\n| Audio | wwise |"
    assert suggestions(make_wiki(overrides=table), "how do I use wwise?") == ["audio"]


@pytest.mark.parametrize("text, skip", [
    ("How do I install mods?", ""),
    ("How do I unlock the 2008 suit?", "off topic"),
    ("did you see the new suit?", "not asking for help"),
    ("did you see it? How do I install mods?", ""),
])
def test_question_shape(wiki, text, skip):
    assert QuestionMatcher(wiki).match(text).skip == skip


@pytest.mark.parametrize("text", ["lol nice suit", "I made a suit slot.", "???", "", "https://example.com/?suit"])
def test_not_a_question(wiki, text):
    assert QuestionMatcher(wiki).match(text) is None
