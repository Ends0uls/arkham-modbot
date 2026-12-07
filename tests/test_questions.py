import pytest
from conftest import make_wiki

from modbot.questions import MAX_SUGGESTIONS, QuestionMatcher, pick

THRESHOLD = 0.65  # the default of AUTO_REPLY_MIN_SCORE


def suggestions(wiki, text):
    return [m.page.name for m in pick(QuestionMatcher(wiki).match(text), THRESHOLD)]


@pytest.mark.parametrize("question, page", [
    ("How do I make a new suit slot?", "adding-skins"),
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
    # Not a question for help
    "nice mesh!", "I added a new suit slot today", "did you see the new suit?", "can you see my new skin?",
    "what do you think of my mesh?", "What are the new skins like?", "Is the rain better in Origins?",
    "lighting looks great, how did you do that?", "Adding Skins",
    # About the game, not about modding
    "What's the best skin in the game?", "How do I unlock the 2008 suit?", "Where can I buy the new skin?",
    "How do I beat the Arkham Knight boss?", "How do I install the game?", "What is your favourite batmobile?",
    "Where can I watch the movie with the new suit?",
    # General chat
    "How are you doing?", "What time is it?", "how does it work", "What are you working on?", "How can I join the team?",
    "Can I post my art here?", "How do I change my name in this server?", "how do I get the modder role",
    "how do I record gameplay with audio on obs", "how do I fix my controller", "???", "",
    # The wiki has no page for it
    "how do I replace textures?",
    # Only in code or a link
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
    matches = QuestionMatcher(wiki).match("how do I make materials glow")
    assert len(matches) > 3 and len(pick(matches, 0.1)) <= MAX_SUGGESTIONS
    assert pick(matches, 1.0) == [] and pick([], 0.5) == []


def test_long_input_is_fast(wiki):
    QuestionMatcher(wiki).match("how do I " + "which what is anyone " * 2000)
