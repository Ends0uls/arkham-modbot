# Dumb word matching for the auto-reply channels.
#
#   score = (title words found in question) * (0.4 + 0.6 * (question words found in title))
#
# both as fractions, after dropping filler and folding synonyms (synonyms.py).

import re
from dataclasses import dataclass

from .synonyms import BOOST, BOOSTS, SYNONYMS
from .wiki import Page, Wiki, title_parts
from .words import singular

MAX_SUGGESTIONS = 3
MAX_GAP = 0.2  # drop anything this far behind the top hit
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

FILLER = """
    3d a about actually again all also am an and any anybody anyone are as at be been but by can could did do does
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

# Titles rarely say which game they're for, so go by section. Stops AK pages
# showing up when someone asks about City.
GAMES = {
    "knight": re.compile(r"\b(?:knight|b?ak)\b"),
    "city": re.compile(r"\b(?<!gotham )(?:city|b?ac)\b"),
    "origins": re.compile(r"\b(?:origins|b?ao)\b"),
    "asylum": re.compile(r"\b(?:asylum|b?aa)\b"),
    "shadow": re.compile(r"\barkham shadow\b"),
}


def _stem(word: str) -> str:
    # crude, but both sides go through it so it only has to be consistent
    word = singular(word)
    if len(word) >= 6 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) >= 5 and word.endswith("ed") and not word.endswith("eed"):
        word = word[:-2]
    elif len(word) >= 4 and word.endswith("e"):
        word = word[:-1]
    return word[:-1] if re.search(r"([b-df-hj-np-tv-z])\1$", word) else word


_SYNONYM_STEMS = {_stem(word): _stem(group[0]) for group in SYNONYMS for word in group}
_FILLER_STEMS = {_stem(w) for w in FILLER}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[’`]", "'", text.lower())).strip()


def tokens(text: str) -> frozenset[str]:
    text = re.sub(r"\bin[- ]?game\b|\bin the game\b", " ", _clean(text))
    stems = (_stem(w) for w in re.findall(r"[a-z0-9_]+", text.replace("'", "")))
    return frozenset(_SYNONYM_STEMS.get(s, s) for s in stems if s not in _FILLER_STEMS)


_BOOST_TOKENS = [(tokens(word), tokens(topic)) for word, topic in BOOSTS.items()]


def _games(text: str) -> set[str]:
    return {game for game, pattern in GAMES.items() if pattern.search(text.lower())}


@dataclass(frozen=True)
class Match:
    page: Page
    score: float


@dataclass(frozen=True)
class Question:
    matches: list[Match]  # best first
    skip: str = ""  # why it shouldn't be answered, whatever the score


class QuestionMatcher:
    def __init__(self, wiki: Wiki):
        self._pages = []
        for page in wiki.pages:
            variants = {tokens(t) for t in (page.title, *title_parts(page.title), *page.extras, *page.phrases)}
            variants.discard(frozenset())
            if variants:
                self._pages.append((page, variants, _games(page.section or "")))

    def match(self, text: str) -> Question | None:
        text = re.sub(r"```.*?```|`[^`]*`|https?://\S+|<[^>\s]+>", " ", text[:MAX_CHARS], flags=re.S)
        asked_games = _games(text)
        found: dict[str, dict[Page, float]] = {}  # skip reason -> scores
        pieces = re.split(r"([.!?\n]+(?:\s|$)|\n)", text) + [""]
        for sentence, end in zip(pieces[::2], pieces[1::2]):
            sentence = _clean(sentence)
            if INTENT.search(sentence):
                skip = "off topic" if OFF_TOPIC.search(sentence) else ""
            elif "?" in end and re.search(r"\w", sentence):
                skip = "not asking for help"
            else:
                continue
            best = found.setdefault(skip, {})
            for page, score in self._scores(sentence, asked_games):
                best[page] = max(score, best.get(page, 0))
        for skip in ("", "off topic", "not asking for help"):
            if skip in found:
                ranked = sorted(found[skip].items(), key=lambda item: -item[1])
                return Question([Match(p, round(s, 2)) for p, s in ranked], skip)
        return None

    def rank(self, text: str) -> list[Match]:
        # like match, but someone picked this message on purpose, so no "is it a question" check
        text = re.sub(r"```.*?```|`[^`]*`|https?://\S+|<[^>\s]+>", " ", text[:MAX_CHARS], flags=re.S)
        asked_games = _games(text)
        best: dict[Page, float] = {}
        for sentence in re.split(r"[.!?\n]+(?:\s|$)|\n", text):
            for page, score in self._scores(_clean(sentence), asked_games):
                best[page] = max(score, best.get(page, 0))
        return [Match(p, round(s, 2)) for p, s in sorted(best.items(), key=lambda item: -item[1])]

    def _scores(self, sentence: str, asked_games: set[str]):
        for pattern in GAMES.values():
            sentence = pattern.sub(" ", sentence)
        asked = tokens(sentence)
        if not asked:
            return
        topics = [topic for word, topic in _BOOST_TOKENS if word <= asked]
        for page, variants, games in self._pages:
            if asked_games and games and not asked_games & games:
                continue
            score = max(self._score(asked, v) for v in variants)
            if any(topic <= v for topic in topics for v in variants):
                score = min(1.0, score + BOOST)
            if score:
                yield page, score

    @staticmethod
    def _score(asked: frozenset[str], title: frozenset[str]) -> float:
        shared = len(asked & title)
        return shared / len(title) * (0.4 + 0.6 * shared / len(asked))


def pick(matches: list[Match], min_score: float) -> list[Match]:
    if not matches:
        return []
    limit = max(min_score, matches[0].score - MAX_GAP)
    return [m for m in matches if m.score >= limit][:MAX_SUGGESTIONS]
