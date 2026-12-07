"""Turning titles and typed words into comparable forms."""

import re
import unicodedata

NOT_PLURAL = {"lens", "physics", "graphics", "series", "news"}


def slugify(text: str) -> str:
    """'Knight's Shading' -> 'knights-shading', 'UE3/UDK documentation' -> 'ue3-udk-documentation'"""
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
    """The form commands are looked up by. Makes ?mesh and ?meshes the same command."""
    return "-".join(singular(part) for part in slugify(word).split("-"))
