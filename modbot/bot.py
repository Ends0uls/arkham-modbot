import logging
import math
import re
import time
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import tasks

from .config import Config
from .questions import pick
from .settings import GuildSettings, SettingsStore
from .setup_menu import SetupDraft, SetupView, channel_problems
from .store import WikiStore
from .watchdog import Watchdog
from .dlc import ALL, Dlc, DlcList
from .wiki import HELP, RESERVED, Collection, Page, Wiki

log = logging.getLogger(__name__)

HEARTBEAT_FILE = Path("/tmp/heartbeat")  # also in the Dockerfile
HEARTBEAT_LIMIT = 10 * 60
RELOAD_COOLDOWN = 60
PREFIX_RE = re.compile(r"\?([a-z0-9_-]{1,100})(?=\s|$)", re.IGNORECASE)
COLOUR = 0xFF7B19  # the wiki's accent colour
PAGE_CHARS = 3500
MAX_LISTS = 5
MAX_MATCHES = 10
SUGGESTION_TIMEOUT = 5 * 60
FIND_MIN_SCORE = 0.3  # right-click "Find wiki page": a person asked, so it can be less sure than auto-answers


class Cooldown:
    def __init__(self, seconds: float, clock=time.monotonic):
        self._seconds = seconds
        self._clock = clock
        self._until: dict[int, float] = {}

    def remaining(self, key: int = 0) -> float:
        return max(0.0, self._until.get(key, -math.inf) - self._clock())

    def hit(self, key: int = 0, seconds: float | None = None) -> bool:
        # seconds: override, servers can set their own
        now = self._clock()
        self._until = {k: t for k, t in self._until.items() if t > now}
        if key in self._until:
            return False
        self._until[key] = now + (self._seconds if seconds is None else seconds)
        return True


def link(page: Page) -> str:
    title = page.title.replace("[", "(").replace("]", ")")
    return f"[{discord.utils.escape_markdown(title)}]({page.url})"


def page_embed(page: Page) -> discord.Embed:
    body = f"{discord.utils.escape_markdown(page.crumb)}\n" if page.crumb else ""
    return discord.Embed(title=page.title[:256], url=page.url, description=body + page.url, colour=COLOUR)


def matches_embed(title: str, pages: list[Page]) -> discord.Embed:
    lines = []
    for page in pages[:MAX_MATCHES]:
        crumb = f"\n{discord.utils.escape_markdown(page.crumb)}" if page.crumb else ""
        lines.append(f"**{link(page)}** `?{page.name}`{crumb}")
    if len(pages) > MAX_MATCHES:
        lines.append(f"…and {len(pages) - MAX_MATCHES} more")
    return discord.Embed(title=title, description="\n".join(lines)[:4096], colour=COLOUR)


def collection_title(collection: Collection) -> str:
    return collection.title or collection.name.replace("-", " ").capitalize()


def collection_embed(collection: Collection) -> discord.Embed:
    embed = matches_embed(collection_title(collection), collection.pages)
    if collection.description:
        embed.description = f"{collection.description}\n\n{embed.description}"[:4096]
    return embed


def collection_choice(collection: Collection) -> app_commands.Choice[str]:
    return app_commands.Choice(name=f"{collection_title(collection)} ({len(collection.pages)} pages)"[:100],
                               value=collection.name)


def answer_embed(word: str, pages: list[Page], wiki: Wiki | None = None) -> discord.Embed:
    if wiki and (collection := wiki.collection(word)):
        return collection_embed(collection)
    return page_embed(pages[0]) if len(pages) == 1 else matches_embed(f"Pages for “{word[:100]}”", pages)


def dlc_line(dlc: Dlc) -> str:
    return f"`{dlc.number}` {discord.utils.escape_markdown(dlc.name)}"


def dlc_embed(dlc: DlcList, found: list[Dlc], title: str) -> discord.Embed:
    lines, shown = [], 0
    for item in found:
        if sum(len(line) + 1 for line in lines) + len(dlc_line(item)) > PAGE_CHARS:
            break
        lines.append(dlc_line(item))
        shown += 1
    if shown < len(found):
        lines.append(f"…and {len(found) - shown} more")
    lines.append(f"\n[{discord.utils.escape_markdown(dlc.page.title)}]({dlc.page.url})")
    return discord.Embed(title=title[:256], description="\n".join(lines), colour=COLOUR)


def list_embeds(wiki: Wiki, pages: list[Page] | None = None, title: str = "Wiki pages",
                collections: list[Collection] | None = None) -> list[discord.Embed]:
    if not wiki.pages:
        return [discord.Embed(title=title, description="No pages are loaded right now.", colour=COLOUR)]
    texts, text, section = [], "", None
    collections = list(wiki.collections.values()) if pages is None else collections or []
    if collections:
        text = "**Collections**\n" + "".join(
            f"`?{c.name}` {discord.utils.escape_markdown(collection_title(c))} ({len(c.pages)} pages)\n"
            for c in collections)
    for page in wiki.pages if pages is None else pages:
        line = f"`?{page.name}` {discord.utils.escape_markdown(page.title)}"
        if page.extras:
            line += " (also " + ", ".join(f"`{w}`" for w in page.extras[:8]) + ")"
        if page.section != section:
            section = page.section
            line = f"\n**{discord.utils.escape_markdown(section or 'Other')}**\n{line}"
        if text and len(text) + len(line) + 1 > PAGE_CHARS:
            texts.append(text)
            text = ""
        text += line + "\n"
    texts.append(text)
    if len(texts) > MAX_LISTS:
        texts = texts[:MAX_LISTS]
        texts[-1] += "…and more: use `/wiki` to search."
    total = len(texts)
    return [
        discord.Embed(title=title[:240] if total == 1 else f"{title[:240]} ({i}/{total})",
                      description=text, colour=COLOUR)
        for i, text in enumerate(texts, 1)
    ]


class SuggestionView(discord.ui.View):
    # "Did you mean" buttons. A click turns the message into that page
    def __init__(self, names: list[str], wiki_source):
        super().__init__(timeout=SUGGESTION_TIMEOUT)
        self.message: discord.Message | None = None
        self._wiki = wiki_source  # callable, the wiki can reload while the buttons are up
        for name in names:
            button = discord.ui.Button(label=f"?{name}"[:80], style=discord.ButtonStyle.secondary)
            button.callback = self._pick(name)
            self.add_item(button)

    def _pick(self, name: str):
        async def callback(interaction: discord.Interaction) -> None:
            wiki = self._wiki()
            pages = wiki.lookup(name)
            if not pages:
                await interaction.response.edit_message(content=f"`?{name}` isn't on the wiki any more.", view=None)
            else:
                await interaction.response.edit_message(content=None, embed=answer_embed(name, pages, wiki), view=None)
            self.stop()
        return callback

    async def on_timeout(self) -> None:
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


def suggestion_reply(names: list[str], wiki_source) -> dict:
    # ?wiki and ?help stay as text, the rest get buttons
    words = [n for n in names if n in (*RESERVED, HELP)]
    pages = [n for n in names if n not in words]
    text = "Did you mean " + " or ".join(f"`?{n}`" for n in names) + "?"
    if not pages:
        return {"content": text}
    return {"content": "Did you mean…" if not words else text, "view": SuggestionView(pages, wiki_source)}


def help_embed(settings: GuildSettings, wiki_url: str) -> discord.Embed:
    # ?help, only mentions what's on in this server
    lines = []
    if settings.commands:
        lines.append("`?name` links a wiki page, like `?mesh`. Reply to someone with it to answer them")
    lines.append("`/wiki` pick a section, then a page or a collection")
    lines.append("`?wiki` or `/wikilist` lists everything")
    if settings.dlc:
        lines.append("`/dlc` finds DLC folder numbers and names")
    if settings.auto_reply and settings.channels:
        channels = ", ".join(f"<#{c}>" for c in sorted(settings.channels)[:5])
        lines.append(f"Ask a question in {channels} and I'll try to link the right page")
    lines.append(f"\nEverything comes from the [Arkham Modding Wiki]({wiki_url}).")
    return discord.Embed(title="How to use me", description="\n".join(lines), colour=COLOUR)


def reply_target(message: discord.Message, bot_id: int) -> discord.MessageReference:
    # ?mesh as a reply should answer whoever got replied to, not the person typing it
    own = message.to_reference(fail_if_not_exists=False)
    ref = message.reference
    if message.type is not discord.MessageType.reply or ref is None or ref.message_id is None:
        return own
    if isinstance(ref.resolved, discord.DeletedReferencedMessage):
        return own
    if isinstance(ref.resolved, discord.Message) and ref.resolved.author.id in (message.author.id, bot_id):
        return own
    return discord.MessageReference(
        message_id=ref.message_id, channel_id=ref.channel_id, guild_id=ref.guild_id, fail_if_not_exists=False)


class ModBot(discord.Client):
    def __init__(self, config: Config, store: WikiStore):
        # message_content also has to be enabled in the dev portal
        intents = discord.Intents(guilds=True, guild_messages=True, message_content=True)
        # shut up about missing voice libs
        discord.VoiceClient.warn_nacl = discord.VoiceClient.warn_dave = False
        super().__init__(
            intents=intents,
            allowed_mentions=discord.AllowedMentions.none(),
            max_messages=None,
            member_cache_flags=discord.MemberCacheFlags.none(),
            chunk_guilds_at_startup=False,
        )
        self.config = config
        self.store = store
        self.cooldown = Cooldown(config.cooldown_seconds)
        self.auto_cooldown = Cooldown(config.auto_reply_cooldown_seconds)
        self.reload_cooldown = Cooldown(RELOAD_COOLDOWN)
        self.settings = SettingsStore(config.cache_dir / "settings.json", GuildSettings(
            config.auto_reply_channel_ids, config.auto_reply_min_score,
            config.auto_reply_cooldown_seconds, config.cooldown_seconds))
        self.settings.load()
        self.watchdog = Watchdog({
            "heartbeat": HEARTBEAT_LIMIT,
            "refresh": 3 * config.refresh_minutes * 60 + 300,
        })
        self.online = False
        self.tree = app_commands.CommandTree(self)
        self._add_slash_commands()
        self.refresh_loop.change_interval(minutes=config.refresh_minutes)

    async def setup_hook(self) -> None:
        self.store.load_cache()
        self.refresh_loop.start()
        self.heartbeat_loop.start()
        self.watchdog.start()
        await self._sync_commands()

    async def _sync_commands(self) -> None:
        # guild and global commands both show up if registered, so clear whichever we're not using
        guilds = [discord.Object(i) for i in sorted(self.config.guild_ids)]
        if not self.config.sync_global:
            for guild in guilds:
                self.tree.copy_global_to(guild=guild)
            self.tree.clear_commands(guild=None)
        for guild in guilds:
            await self._sync(guild)
        await self._sync(None)

    async def _sync(self, guild: discord.abc.Snowflake | None) -> None:
        where = f"to guild {guild.id}" if guild else "globally"
        try:
            await self.tree.sync(guild=guild)
        except discord.Forbidden:
            log.error("Could not sync slash commands %s: is the bot in that server, invited with the "
                      "applications.commands scope?", where)
        except (discord.HTTPException, app_commands.AppCommandError) as exc:
            log.error("Could not sync slash commands %s: %s", where, exc)
        else:
            if self.tree.get_commands(guild=guild):
                log.info("Slash commands synced %s", where)

    async def on_guild_join(self, guild: discord.Guild) -> None:
        # startup sync 403s if we weren't in the server yet
        if guild.id in self.config.guild_ids and not self.config.sync_global:
            await self._sync(guild)

    @tasks.loop(minutes=5)
    async def refresh_loop(self) -> None:
        try:
            await self.store.refresh()
        except Exception:  # tasks.loop dies on unhandled exceptions
            log.exception("Unexpected error while refreshing the page list")
        # beat even if the fetch failed, GitHub being down isn't our problem
        self.watchdog.beat("refresh")

    @tasks.loop(minutes=1)
    async def heartbeat_loop(self) -> None:
        self.beat()

    def beat(self) -> None:
        if not self.online:
            return
        self.watchdog.beat("heartbeat")
        try:
            HEARTBEAT_FILE.touch()
        except OSError as exc:
            log.error("Could not write the heartbeat: %s", exc)

    async def on_ready(self) -> None:
        log.info("Connected as %s in %d server(s)", self.user, len(self.guilds))
        self.online = True
        self.beat()

    async def on_resumed(self) -> None:
        self.online = True
        self.beat()

    async def on_disconnect(self) -> None:
        self.online = False

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.webhook_id or message.guild is None:
            return
        settings = self.settings.get(message.guild.id)
        if match := PREFIX_RE.match(message.content):
            if settings.commands:
                await self._prefix_command(message, match, settings)
        elif settings.auto_reply and self._auto_reply_here(message.channel, settings):
            await self._answer_question(message, settings)

    async def _prefix_command(self, message: discord.Message, match: re.Match, settings: GuildSettings) -> None:
        word = match[1].lower()
        wiki = self.store.wiki
        own = message.to_reference(fail_if_not_exists=False)
        if word == HELP:
            replies = [(own, {"embed": help_embed(settings, self.config.wiki_url)})]
        elif word in RESERVED:
            replies = [(own, {"embed": embed}) for embed in list_embeds(wiki)]
        elif pages := wiki.lookup(word):
            replies = [(reply_target(message, self.user.id), {"embed": answer_embed(word, pages, wiki)})]
        elif message.content.strip() == match[0] and (close := wiki.suggestions(word)):
            # only a bare ?word, otherwise "?what are you doing" gets suggestions
            replies = [(own, suggestion_reply(close, lambda: self.store.wiki))]
        else:
            return
        if self.cooldown.hit(message.author.id, settings.user_cooldown):
            await self._send(message.channel, replies)

    def _auto_reply_here(self, channel, settings: GuildSettings) -> bool:
        # threads and forum posts count as their parent
        ids = settings.channels
        return channel.id in ids or getattr(channel, "parent_id", None) in ids

    async def _answer_question(self, message: discord.Message, settings: GuildSettings) -> None:
        question = self.store.matcher.match(message.content)
        if question is None:
            return
        chosen = pick(question.matches, settings.min_score)
        reason = question.skip
        if not reason and not chosen:
            reason = "score too low" if question.matches else "no match"
        if not reason and not self.auto_cooldown.hit(getattr(message.channel, "parent_id", None) or message.channel.id,
                                                        settings.answer_cooldown):
            reason = "channel cooldown"

        # link instead of text, so what people write doesn't end up in the log
        top = ", ".join(f"{m.page.name} {m.score:.2f}" for m in question.matches[:3]) or "-"
        log.info("Question %s: %s | %s", message.jump_url, f"not answered ({reason})" if reason else "answered", top)
        if not reason:
            embed = matches_embed("This might help", [m.page for m in chosen])
            await self._send(message.channel, [(message.to_reference(fail_if_not_exists=False), {"embed": embed})])

    @staticmethod
    async def _send(channel, replies) -> None:
        try:
            for reference, content in replies:
                sent = await channel.send(reference=reference, **content)
                if "view" in content:
                    content["view"].message = sent  # so it can drop its buttons later
        except discord.Forbidden:
            log.warning("Missing permissions to answer in channel %s", channel.id)
        except discord.HTTPException as exc:
            log.error("Could not answer in channel %s: %s", channel.id, exc)

    def _add_slash_commands(self) -> None:
        @self.tree.command(name="wiki", description="Link a page or a collection of the modding wiki")
        @app_commands.describe(section="Which part of the wiki", kind="Page or collection",
                               name="Which one, leave it empty for the list")
        @app_commands.rename(kind="type")
        @app_commands.choices(kind=[app_commands.Choice(name="Page", value="page"),
                                    app_commands.Choice(name="Collection", value="collection")])
        @app_commands.guild_only()
        async def wiki(interaction: discord.Interaction, section: str, kind: app_commands.Choice[str],
                       name: str = "") -> None:
            if kind.value == "collection":
                await self.slash_wiki(interaction, section, collection=name or None)
            else:
                await self.slash_wiki(interaction, section, name)

        @wiki.autocomplete("section")
        async def complete_section(_: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
            return [app_commands.Choice(name=title[:100], value=value)
                    for value, (title, _) in self._sections().items() if current.lower() in title.lower()][:25]

        @wiki.autocomplete("name")
        async def complete_name(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
            # the list depends on the type picked before it
            text = current.lower().strip().removeprefix("?")
            section = self._section(str(getattr(interaction.namespace, "section", "") or ""))
            if getattr(interaction.namespace, "type", None) == "collection":
                found = self._collections(section) if section else self.store.wiki.collections.values()
                return [collection_choice(c) for c in found
                        if text in c.name or text in collection_title(c).lower()][:25]
            if section is None:
                return [app_commands.Choice(name=p.label[:100], value=p.name)
                        for p in self.store.wiki.search(current)]
            return [app_commands.Choice(name=p.label[:100], value=p.name) for p in self._sections()[section][1]
                    if text in p.label.lower() or text in p.name or any(text in w for w in p.extras)][:25]

        @self.tree.command(name="wikilist", description="List all wiki pages and their commands")
        @app_commands.guild_only()
        async def wikilist(interaction: discord.Interaction) -> None:
            await self.slash_list(interaction)

        @self.tree.command(name="wikireload", description="Check the wiki for new pages right now")
        @app_commands.guild_only()
        async def wikireload(interaction: discord.Interaction) -> None:
            await self.slash_reload(interaction)

        @self.tree.command(name="dlc", description="DLC folder numbers: give a number for the name, a name for the number")
        @app_commands.describe(game="Which game", search="Folder number, part of the name, or 'all'")
        @app_commands.guild_only()
        async def dlc(interaction: discord.Interaction, game: str, search: str = "all") -> None:
            await self.slash_dlc(interaction, game, search)

        @dlc.autocomplete("game")
        async def complete_game(_: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
            # still matches "ak" when typed, it just isn't shown
            return [app_commands.Choice(name=d.game[:100], value=prefix)
                    for prefix, d in self.store.dlc.items() if current.lower() in f"{prefix} {d.game}".lower()]

        @dlc.autocomplete("search")
        async def complete_dlc(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
            found = self._dlc_list(str(getattr(interaction.namespace, "game", "") or ""))
            if found is None:
                return []
            items = found.items if current.strip().lower() in ALL else found.find(current)
            return [app_commands.Choice(name=f"{d.number} {d.name}"[:100], value=d.number) for d in items[:25]]

        self._add_setup_commands()
        self._add_find_command()

    def _add_find_command(self) -> None:
        # right-click a message > Apps > Find wiki page. Open to everyone, owners can limit it in Integrations
        @app_commands.guild_only()
        async def find(interaction: discord.Interaction, message: discord.Message) -> None:
            await self.find_page(interaction, message)

        self.tree.add_command(app_commands.ContextMenu(name="Find wiki page", callback=find))

    async def find_page(self, interaction: discord.Interaction, message: discord.Message) -> None:
        if await self._on_cooldown(interaction):
            return
        if not message.content.strip():
            await interaction.response.send_message("That message has no text to go on.", ephemeral=True)
            return
        matches = self.store.matcher.rank(message.content)
        chosen = pick(matches, FIND_MIN_SCORE)
        scores = ", ".join(f"{m.page.name} {m.score:.2f}" for m in matches[:3]) or "-"
        log.info("Find wiki page by user %s on %s: %s | %s", interaction.user.id, message.jump_url,
                 f"posted {len(chosen)}" if chosen else "nothing", scores)
        if not chosen:
            await interaction.response.send_message(
                "Couldn't find a page that fits that message. Try `/wiki`.", ephemeral=True)
            return
        embed = matches_embed("This might help", [m.page for m in chosen])
        embed.set_footer(text=f"Suggested by {interaction.user.display_name}"[:200])
        await interaction.response.defer(ephemeral=True)
        try:
            await message.channel.send(embed=embed, reference=message.to_reference(fail_if_not_exists=False))
        except discord.HTTPException as exc:
            log.warning("Find wiki page could not post in channel %s: %s", message.channel.id, exc)
            await interaction.followup.send("I can't post in this channel, here it is so you can share it:",
                                            embed=embed, ephemeral=True)
            return
        await interaction.followup.send("Posted under their message.", ephemeral=True)

    def _add_setup_commands(self) -> None:
        # Manage Server by default, owners can hand it out under Server Settings > Integrations
        @self.tree.command(name="setup", description="Set the bot up for this server (only you see the menu)")
        @app_commands.default_permissions(manage_guild=True)
        @app_commands.guild_only()
        async def setup(interaction: discord.Interaction) -> None:
            await self.open_setup(interaction)

    async def open_setup(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        view = SetupView(SetupDraft(self.settings, interaction.guild_id), interaction.user.id,
                         lambda channel: channel_problems(guild, channel), self.explain, interaction, log)
        await interaction.response.send_message(embed=view.embed(), view=view, ephemeral=True)

    def explain(self, text: str, settings: GuildSettings) -> str:
        # /setup's test button: what would happen to this message in an auto-answer channel
        question = self.store.matcher.match(text)
        note = "" if settings.auto_reply else "\n-# Auto-answers are off right now, so it wouldn't post anything."
        if question is None:
            return "Not a question as far as the bot can tell, so it'd ignore it." + note
        scores = ", ".join(f"{m.page.title} {m.score:.2f}" for m in question.matches[:3]) or "no page matched"
        if question.skip:
            return f"It wouldn't answer, the question looks {question.skip}. Scores: {scores}" + note
        chosen = pick(question.matches, settings.min_score)
        if not chosen:
            return f"It wouldn't answer, nothing scores {settings.min_score:g} or more. Scores: {scores}" + note
        lines = "\n".join(f"- {link(m.page)} ({m.score:.2f})" for m in chosen)
        return f"It would answer with:\n{lines}" + note

    def _dlc_list(self, game: str) -> DlcList | None:
        game = game.strip().lower()
        return next((d for prefix, d in self.store.dlc.items()
                     if game in (prefix, d.game.lower())), None)

    async def slash_dlc(self, interaction: discord.Interaction, game: str, search: str) -> None:
        if not self.settings.get(interaction.guild_id).dlc:
            await interaction.response.send_message("/dlc is turned off on this server.", ephemeral=True)
            return
        if await self._on_cooldown(interaction):
            return
        dlc = self._dlc_list(game)
        if dlc is None:
            known = ", ".join(d.game for d in self.store.dlc.values()) or "none right now"
            await interaction.response.send_message(f"No DLC list for that game. Have: {known}.", ephemeral=True)
            return
        search = search.strip()
        if search.lower() in ALL:
            embed = dlc_embed(dlc, dlc.items, f"{dlc.game} DLC folders")
        elif found := dlc.find(search):
            embed = dlc_embed(dlc, found, f"{dlc.game} DLC: {search[:100]}")
        else:
            await interaction.response.send_message(
                f"Nothing in the {dlc.game} DLC list matches that. Try `all`.", ephemeral=True)
            return
        await interaction.response.send_message(embed=embed)

    async def _on_cooldown(self, interaction: discord.Interaction) -> bool:
        if self.cooldown.hit(interaction.user.id, self.settings.get(interaction.guild_id).user_cooldown):
            return False
        await interaction.response.send_message("Slow down a little, try again in a few seconds.", ephemeral=True)
        return True

    def _sections(self) -> dict[str, tuple[str, list[Page]]]:
        return self.store.wiki.sections()

    def _collections(self, value: str) -> list[Collection]:
        home = None if value == "general" else self._sections()[value][0]
        return [c for c in self.store.wiki.collections.values() if c.section == home]

    def _section(self, text: str) -> str | None:
        # the value from the list, or a name typed by hand
        text = text.strip().lower()
        return next((value for value, (name, _) in self._sections().items() if text in (value, name.lower())), None)

    def _find_collection(self, text: str, section: str | None) -> Collection | None:
        text = text.strip().removeprefix("?")
        found = self.store.wiki.collection(text) or next(
            (c for c in self.store.wiki.collections.values() if collection_title(c).lower() == text.lower()), None)
        return found if found and (section is None or found in self._collections(section)) else None

    async def slash_wiki(self, interaction: discord.Interaction, section: str, page: str = "",
                         collection: str | None = "") -> None:
        # collection=None: the collection type with nothing picked, so list just those
        if await self._on_cooldown(interaction):
            return
        wiki = self.store.wiki
        value = self._section(section)
        word = page.strip().removeprefix("?")
        if collection is None:
            if value is None:
                await interaction.response.send_message("Pick a section from the list.", ephemeral=True)
                return
            name = self._sections()[value][0]
            found = self._collections(value)
            if not found:
                await interaction.response.send_message(f"{name} has no collections yet.", ephemeral=True)
                return
            embed = list_embeds(wiki, [], f"{name} collections", found)[0]
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        if value is None and not word and not collection.strip():
            await interaction.response.send_message("Pick a section from the list.", ephemeral=True)
            return
        if not word and not collection.strip():
            name, pages = self._sections()[value]
            embeds = list_embeds(wiki, pages, name, self._collections(value))
            await interaction.response.send_message(embed=embeds[0], ephemeral=True)
            for embed in embeds[1:]:
                await interaction.followup.send(embed=embed, ephemeral=True)
            return

        embeds = []
        if collection.strip():
            if (found_collection := self._find_collection(collection, value)) is None:
                where = f" in {self._sections()[value][0]}" if value else ""
                await interaction.response.send_message(f"There is no collection like that{where}.", ephemeral=True)
                return
            embeds.append(collection_embed(found_collection))
        if word:
            found = wiki.lookup(word)
            if value is not None:
                in_section = self._sections()[value][1]
                found = [p for p in found if p in in_section] or [
                    p for p in in_section if p.label.lower() == word.lower()] or found
            if not found:
                close = wiki.suggest(word)
                hint = f"Did you mean `{close}`?" if close else "Use `/wikilist` to see all of them."
                await interaction.response.send_message(f"There is no page with that name. {hint}", ephemeral=True)
                return
            embeds.append(answer_embed(word, found))
        if len(embeds) == 1:
            await interaction.response.send_message(embed=embeds[0])
        else:
            await interaction.response.send_message(embeds=embeds)

    async def slash_list(self, interaction: discord.Interaction) -> None:
        if await self._on_cooldown(interaction):
            return
        first, *rest = list_embeds(self.store.wiki)
        await interaction.response.send_message(embed=first, ephemeral=True)
        for embed in rest:
            await interaction.followup.send(embed=embed, ephemeral=True)

    async def slash_reload(self, interaction: discord.Interaction) -> None:
        if not self.reload_cooldown.hit():
            seconds = math.ceil(self.reload_cooldown.remaining())
            await interaction.response.send_message(
                f"The wiki was just reloaded. Try again in {seconds} s.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        log.info("Reload requested by user %s", interaction.user.id)
        result = await self.store.refresh(force=True)
        text = f"{'✅' if result.ok else '❌'} {result.message}"
        await interaction.followup.send(text if len(text) <= 1900 else text[:1900] + "…", ephemeral=True)
