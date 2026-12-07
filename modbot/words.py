import re
import unicodedata

NOT_PLURAL = {"lens", "physics", "graphics", "series", "news"}


def slugify(text: str) -> str:
    text = re.sub(r"['’`]", "", text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9_]+", "-", text).strip("-_")[:80].strip("-_")


def singular(word: str) -> str:
    if len(word) < 4 or word in NOT_PLURAL or re.search(r"(ss|us|is|as)$", word):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if re.search(r"(sh|ch|x|ss|z)es$", word):
        return word[:-2]
    return word.removesuffix("s")


def key(word: str) -> str:
    # ?mesh and ?meshes end up as the same key
    return "-".join(singular(part) for part in slugify(word).split("-"))
