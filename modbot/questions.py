"""
Matches plain-language questions to pages, for the auto-reply channels.

A sentence must look like someone asking for help (INTENT) and not be about
playing, buying or opinions (OFF_TOPIC). Its words are then compared with the
words of each page title, title part and trigger phrase:

    score = share of the title's words that are in the question
            * (0.4 + 0.6 * share of the question's words that are in the title)

Filler words and general modding verbs count on neither side, and synonyms count
as the same word, so "How do I make a new suit slot?" is a perfect match for
"Adding Skins".
"""

import re
from dataclasses import dataclass

from .wiki import Page, Wiki, title_parts
from .words import singular

MAX_SUGGESTIONS = 3
MAX_GAP = 0.2  # leave out pages that score this much lower than the best one
MAX_CHARS = 1000

_PEOPLE = r"(?:any|some)(?:one|body)"
_HELP = r"(?:way|guide|tutorial|page|tool|docs?|documentation|wiki|discord|explanation)s?"
INTENT = re.compile(rf"""\b(?:
    how\ (?:do|can|could|should|would|to|does)\b
  | where\ (?:do|can|could|should|would)\ (?:i|we|you|one)\b
  | where\ (?:is|are)\b.*\b(?:folder|file|guide|tutorial)s?\b
  | which\b.*\b(?:folder|file|material|mesh)(?:es|s)?\b
  | what(?:'?s|\ is|\ are)\ (?!the\ new|new|your|that|this|these|those|up\b)
  | what\ (?:does|do)\b.*\b(?:mean|do)\b
  | why\ (?:is|are|does|do)\ (?:my|the)\b
  | can\ (?:i|we|{_PEOPLE})\b
  | can\ you\ (?:explain|tell|show|help|teach)\b
  | is\ it\ possible\b
  | (?:is|are)\ there\ (?:(?:a|an|any|some)\ )?(?:good\ )?{_HELP}\b
  | {_PEOPLE}\ (?:know|knows|explain|help)\b
  | {_PEOPLE}\ (?:have|has|got)\ (?:a|any|some)\ (?:good\ )?{_HELP}\b
  | (?:need|want)\ (?:some\ )?help\ (?:with|on)\b
  | (?:guide|tutorial)s?\ (?:on|for|to|about)\b
)""", re.X)

OFF_TOPIC = re.compile(r"""\b(?:
    buy|bought|price|cost|sale|refund|trailer|boss|mission|quest|achievement|trophy|unlock\w*
  | beat|defeat|drive|favou?rite|opinion|you\ (?:guys\ )?think|name\ of|my\ (?:user|nick)?name|release\ date|come\ out|coming\ out
  | best\ (?!way|practice|method) | play\ (?:as|the\ game|arkham|batman)
  | (?:start|launch|run|install|download|uninstall)\ (?:the|this|my)\ game
)\b""", re.X)

# Words that mean the same when people ask about modding.
PHRASES = [
    (r"\b(?:suit|skin|costume) slots?\b", "skin"),
    (r"\b3d models?\b", "mesh"),
    (r"\bin[- ]?game\b|\bin the game\b", " "),
]
SYNONYMS = {
    "suit": "skin", "costume": "skin", "outfit": "skin",
    "model": "mesh",
    "sound": "audio", "music": "audio", "voice": "audio", "sfx": "audio",
    "animation": "anim", "animate": "anim",
    "material": "shading", "shader": "shading",
    "color": "colour",
    "anisotropic": "aniso", "anisotropy": "aniso",
    "glow": "emissive",
    "character": "char",
}

FILLER = """
    a about actually again all also am an and any anybody anyone are as at be been but by can could did do does
    doing done down else even for from good got guys had has have hello help here hey hi how i if im in into is it
    its ive just know let like lot me mean most my need new no not now of off ok on one only or our out please
    possible really right same should so some somebody someone something stuff sure than thank thanks that the
    their them then there these they thing this those to too try trying up us very want was way we well were what
    whats when where which who why will with without would yes yet you your
    add change correct correctly create custom edit enable explain export extra find fix get getting give go
    import look make making modify own properly put replace see set setup show swap tell turn understand use
    used using work working
    arkham batman knight mod modded modder modding wiki game
    command concept documentation docs explained explanation file guide interest introduction knowledge list page
    proper section specific tutorial useful wip
""".split()

# Which game a section or question is about. A question that names another game than
# the section's gets no suggestion from it: most titles do not say which game they are for.
GAMES = {
    "knight": re.compile(r"\b(?:knight|b?ak)\b"),
    "city": re.compile(r"\b(?<!gotham )(?:city|b?ac)\b"),
    "origins": re.compile(r"\b(?:origins|b?ao)\b"),
    "asylum": re.compile(r"\b(?:asylum|b?aa)\b"),
    "shadow": re.compile(r"\barkham shadow\b"),
}


def _stem(word: str) -> str:
    """Crude, but the same for both sides: shading/shade/shades -> shad, adding/add -> ad"""
    word = singular(word)
    if len(word) >= 6 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) >= 5 and word.endswith("ed") and not word.endswith("eed"):
        word = word[:-2]
    elif len(word) >= 4 and word.endswith("e"):
        word = word[:-1]
    return word[:-1] if re.search(r"([b-df-hj-np-tv-z])\1$", word) else word


_SYNONYM_STEMS = {_stem(a): _stem(b) for a, b in SYNONYMS.items()}
_FILLER_STEMS = {_stem(w) for w in FILLER}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[’`]", "'", text.lower())).strip()


def tokens(text: str) -> frozenset[str]:
    text = _clean(text)
    for pattern, replacement in PHRASES:
        text = re.sub(pattern, replacement, text)
    stems = (_stem(w) for w in re.findall(r"[a-z0-9_]+", text.replace("'", "")))
    return frozenset(_SYNONYM_STEMS.get(s, s) for s in stems if s not in _FILLER_STEMS)


def _games(text: str) -> set[str]:
    return {game for game, pattern in GAMES.items() if pattern.search(text.lower())}


@dataclass(frozen=True)
class Match:
    page: Page
    score: float


class QuestionMatcher:
    def __init__(self, wiki: Wiki):
        self._pages = []
        for page in wiki.pages:
            variants = {tokens(t) for t in (page.title, *title_parts(page.title), *page.phrases)}
            variants.discard(frozenset())
            if variants:
                self._pages.append((page, variants, _games(page.section or "")))

    def match(self, text: str) -> list[Match]:
        """All pages with a score above 0, best first. Empty if the text is not a question for the wiki."""
        text = re.sub(r"```.*?```|`[^`]*`|https?://\S+|<[^>\s]+>", " ", text[:MAX_CHARS], flags=re.S)
        best: dict[Page, float] = {}
        asked_games = _games(text)
        for sentence in re.split(r"[.!?\n]+(?:\s|$)|\n", text):
            sentence = _clean(sentence)
            if not INTENT.search(sentence) or OFF_TOPIC.search(sentence):
                continue
            # A named game only picks the section, it is not part of the topic.
            for pattern in GAMES.values():
                sentence = pattern.sub(" ", sentence)
            asked = tokens(sentence)
            if not asked:
                continue
            for page, variants, games in self._pages:
                if asked_games and games and not asked_games & games:
                    continue
                score = max(self._score(asked, v) for v in variants)
                if score > best.get(page, 0):
                    best[page] = score
        return [Match(p, round(s, 2)) for p, s in sorted(best.items(), key=lambda item: -item[1])]

    @staticmethod
    def _score(asked: frozenset[str], title: frozenset[str]) -> float:
        shared = len(asked & title)
        return shared / len(title) * (0.4 + 0.6 * shared / len(asked))


def pick(matches: list[Match], min_score: float) -> list[Match]:
    """The matches that are good enough to post."""
    if not matches:
        return []
    limit = max(min_score, matches[0].score - MAX_GAP)
    return [m for m in matches if m.score >= limit][:MAX_SUGGESTIONS]
