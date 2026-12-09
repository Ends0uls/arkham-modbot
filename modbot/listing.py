"""Dump every command the live wiki generates: python -m modbot.listing"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

from .config import load_config
from .store import WikiStore
from .wiki import Wiki
from .words import key


def describe(wiki: Wiki) -> str:
    lines, section = [], ""
    everything = {**wiki.keywords, **wiki.parts, **wiki.qualified, **wiki.titles, **wiki.extras}
    short = {**wiki.parts, **wiki.keywords}
    for page in wiki.pages:
        if page.section != section:
            section = page.section
            prefix = f"  (prefix: {page.prefix}-)" if page.prefix else ""
            lines.append(f"\n## {section or 'No section'}{prefix}")
        also = [w for w in short if wiki.lookup(w) == [page] and w != key(page.name)]
        also = list(dict.fromkeys([*page.extras, *also]))
        lines.append(f"?{page.name:<36} {page.title}" + (f"   [also: {', '.join(also)}]" if also else ""))
        lines.append(f"{'':<38}{page.url}")
    lines.append("\n## Words that match several pages (the bot replies with the list)")
    for word in sorted(everything):
        pages = wiki.lookup(word)
        if len(pages) > 1:
            lines.append(f"?{word:<20} {', '.join(p.name for p in pages)}")
    if wiki.collections:
        lines.append("\n## Collections")
        lines += [f"?{c.name:<20} {', '.join(p.name for p in c.pages)}" for c in wiki.collections.values()]
    lines += [f"WARNING {w}" for w in wiki.warnings]
    return "\n".join(lines)


def main() -> int:
    # dummy token, this only hits GitHub
    config = load_config({"DISCORD_TOKEN": "-", "GUILD_IDS": "1", **{k: v for k, v in os.environ.items() if v}})
    with tempfile.TemporaryDirectory() as empty:
        store = WikiStore(config.source_url, config.overrides_path, config.wiki_url, Path(empty))
        result = asyncio.run(store.refresh())
    print(result.message)
    if result.ok:
        print(describe(store.wiki))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
