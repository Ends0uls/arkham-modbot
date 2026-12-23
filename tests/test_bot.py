import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from conftest import make_wiki

from modbot import bot as bot_module
from modbot.bot import Cooldown, ModBot, list_embeds
from modbot.config import load_config
from modbot.questions import QuestionMatcher
from modbot.store import RefreshResult, WikiStore

URL = "https://wiki.arkhammodding.dev/batman-arkham-knight/meshes"
BOT_ID, EXPERT, BEGINNER = 1, 2, 3
HELP_CHANNEL = 60
QUESTION = "How do I make a new suit slot?"


def make_bot(tmp_path, **env):
    config = load_config({"DISCORD_TOKEN": "x", "GUILD_IDS": "8,9", "COOLDOWN_SECONDS": "60", "CACHE_DIR": str(tmp_path),
                          "AUTO_REPLY_CHANNEL_IDS": str(HELP_CHANNEL), **env})
    store = WikiStore(config.source_url, config.overrides_path, config.wiki_url, tmp_path)
    store.wiki = make_wiki()
    store.matcher = QuestionMatcher(store.wiki)
    bot = ModBot(config, store)
    bot._connection.user = SimpleNamespace(id=BOT_ID)
    return bot


def user(id, bot=False):
    return SimpleNamespace(id=id, bot=bot)


def message(content, author=EXPERT, reply_to=None, channel=50, parent=None, **changes):
    # reply_to: author id, "unknown" or "deleted"
    fields = dict(
        id=100, jump_url=f"https://discord.com/channels/9/{channel}/100", content=content, author=user(author), webhook_id=None, guild=SimpleNamespace(id=9),
        channel=SimpleNamespace(id=channel, parent_id=parent, send=AsyncMock()),
        type=discord.MessageType.default, reference=None,
        to_reference=lambda **kw: discord.MessageReference(message_id=100, channel_id=channel, **kw),
    )
    if reply_to is not None:
        reference = discord.MessageReference(message_id=200, channel_id=channel)
        if reply_to == "deleted":
            reference.resolved = Mock(spec=discord.DeletedReferencedMessage)
        elif reply_to != "unknown":
            reference.resolved = Mock(spec=discord.Message, author=user(reply_to))
        fields.update(type=discord.MessageType.reply, reference=reference)
    return SimpleNamespace(**{**fields, **changes})


def say(bot, msg):
    asyncio.run(bot.on_message(msg))
    return [call.kwargs for call in msg.channel.send.await_args_list]


@pytest.mark.parametrize("text", ["?mesh", "?MESHES", "?ak-meshes", "?mesh have a look at this"])
def test_page(tmp_path, text):
    [sent] = say(make_bot(tmp_path), message(text))
    assert (sent["embed"].title, sent["embed"].url) == ("Meshes", URL)
    assert sent["reference"].message_id == 100


def test_collision_is_answered_with_a_list(tmp_path):
    [sent] = say(make_bot(tmp_path), message("?rain", reply_to=BEGINNER))
    text = sent["embed"].description
    assert "`?meshes-rain`" in text and "`?knights-shading-rain`" in text
    assert f"({URL}/concepts/rain)" in text
    assert sent["reference"].message_id == 200


@pytest.mark.parametrize("reply_to, expected", [
    (BEGINNER, 200), ("unknown", 200), (EXPERT, 100), (BOT_ID, 100), ("deleted", 100),
])
def test_reply_targeting(tmp_path, reply_to, expected):
    [sent] = say(make_bot(tmp_path), message("?mesh", reply_to=reply_to))
    assert sent["reference"].message_id == expected
    assert sent["reference"].fail_if_not_exists is False


def test_suggestion_goes_to_the_person_who_typed_it(tmp_path):
    [sent] = say(make_bot(tmp_path), message("?partcles", reply_to=BEGINNER))
    assert sent["content"] == "Did you mean…"
    assert [b.label for b in sent["view"].children] == ["?particles"]
    assert sent["reference"].message_id == 100


@pytest.mark.parametrize("text", [
    "?ban", "?", "??", "?!", "mesh", "what ?mesh", "?partcles are hard", "? mesh", "", QUESTION])
def test_silence(tmp_path, text):
    assert say(make_bot(tmp_path), message(text)) == []


@pytest.mark.parametrize("changes", [{"author": user(5, bot=True)}, {"webhook_id": 5}, {"guild": None}])
@pytest.mark.parametrize("text", ["?mesh", QUESTION])
def test_ignores_bots_webhooks_and_dms(tmp_path, text, changes):
    msg = message(text, channel=HELP_CHANNEL)
    vars(msg).update(changes)
    assert say(make_bot(tmp_path), msg) == []


def test_cooldown_is_per_user(tmp_path):
    bot = make_bot(tmp_path)
    assert say(bot, message("?ban")) == []
    assert len(say(bot, message("?mesh"))) == 1
    assert say(bot, message("?mesh")) == []
    assert len(say(bot, message("?mesh", author=BEGINNER))) == 1


def test_cooldown_expires_and_forgets():
    now = [0.0]
    cooldown = Cooldown(3, clock=lambda: now[0])
    assert cooldown.remaining(1) == 0
    assert cooldown.hit(1) and not cooldown.hit(1)
    now[0] = 1.0
    assert cooldown.remaining(1) == 2
    now[0] = 3.0
    assert cooldown.hit(2)
    assert list(cooldown._until) == [2]
    assert cooldown.hit(1)


def test_missing_permission_does_not_raise(tmp_path):
    msg = message("?mesh")
    msg.channel.send.side_effect = discord.Forbidden(Mock(status=403, reason="no"), "Missing Permissions")
    say(make_bot(tmp_path), msg)


@pytest.mark.parametrize("text", ["?wiki", "?guides", "?Guides"])
def test_list(tmp_path, text):
    sent = say(make_bot(tmp_path), message(text))
    everything = "".join(s["embed"].description for s in sent)
    assert everything.count("`?") == 78
    assert "`?adding-skins` Adding Skins" in everything


def test_long_list_is_split():
    wiki = make_wiki("\n".join(f"* [Page number {i}](p{i}.md)" for i in range(300)))
    embeds = list_embeds(wiki)
    assert 1 < len(embeds) <= 5
    assert all(len(e.description) <= 4096 for e in embeds)
    assert "".join(e.description for e in embeds).count("`?page-number-") == 300


@pytest.mark.parametrize("where", [{"channel": HELP_CHANNEL}, {"channel": 61, "parent": HELP_CHANNEL}])
def test_question_is_answered_and_its_scores_logged(tmp_path, caplog, where):
    with caplog.at_level(logging.INFO):
        [sent] = say(make_bot(tmp_path), message(QUESTION, **where))
    assert "/adding-skins)" in sent["embed"].description
    assert sent["reference"].message_id == 100
    assert "/100: answered | adding-skins 0.95, skin-showcase 0.60" in caplog.text
    assert "suit slot" not in caplog.text


@pytest.mark.parametrize("text, logged", [
    ("why is my cape clipping through the body", "not answered (score too low) | capes 0.55"),
    ("How do I unlock the suit?", "not answered (off topic) | adding-skins"),
    ("did you see the new suit?", "not answered (not asking for help) | adding-skins"),
    ("How do I replace textures?", "not answered (no match) | -"),
])
def test_unanswered_questions_are_logged(tmp_path, caplog, text, logged):
    with caplog.at_level(logging.INFO):
        assert say(make_bot(tmp_path), message(text, channel=HELP_CHANNEL)) == []
    assert logged in caplog.text


def test_only_the_top_3_are_logged(tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        say(make_bot(tmp_path), message("How do I make materials glow?", channel=HELP_CHANNEL))
    [line] = [r.getMessage() for r in caplog.records if "Question" in r.getMessage()]
    assert line.partition(" | ")[2].count(",") == 2


@pytest.mark.parametrize("text, channel", [("lol nice suit", HELP_CHANNEL), (QUESTION, 50)])
def test_chatter_and_other_channels_are_not_logged(tmp_path, caplog, text, channel):
    with caplog.at_level(logging.INFO):
        assert say(make_bot(tmp_path), message(text, channel=channel)) == []
    assert "Question" not in caplog.text


def test_question_cooldown_is_per_channel(tmp_path, caplog):
    bot = make_bot(tmp_path, AUTO_REPLY_CHANNEL_IDS="60,70")
    assert len(say(bot, message(QUESTION, channel=60))) == 1
    with caplog.at_level(logging.INFO):
        assert say(bot, message(QUESTION, channel=60, author=BEGINNER)) == []
    assert "not answered (channel cooldown) | adding-skins" in caplog.text
    assert len(say(bot, message(QUESTION, channel=70))) == 1
    assert len(say(bot, message("?mesh", channel=60))) == 1


def interaction(user_id=EXPERT):
    return SimpleNamespace(user=user(user_id), guild_id=9, response=AsyncMock(), followup=AsyncMock())


def test_command_names(tmp_path):
    assert {c.name for c in make_bot(tmp_path).tree.get_commands()} == {"wiki", "wikilist", "wikireload", "dlc", "setup", "Find wiki page"}


def test_slash_wiki(tmp_path):
    bot = make_bot(tmp_path, COOLDOWN_SECONDS="0")

    def ask(section, name=""):
        i = interaction()
        asyncio.run(bot.slash_wiki(i, section, name))
        return i.response.send_message.await_args

    assert ask("ak", "meshes").kwargs["embed"].url == URL
    assert ask("Batman: Arkham Knight", "Adding Skins").kwargs["embed"].title == "Adding Skins"
    assert ask("ak", "showcase-pose").kwargs["embed"].title == "Showcase Pose"
    assert ask("general", "terminology").kwargs["embed"].title == "Terminology"
    assert "knights-shading-rain" in ask("ak", "rain").kwargs["embed"].description
    assert ask("", "meshes").kwargs["embed"].url == URL  # typed without picking a section
    missing = ask("ak", "@everyone")
    assert "@everyone" not in missing.args[0] and missing.kwargs["ephemeral"]


def test_slash_wiki_without_a_page_lists_the_section(tmp_path):
    bot = make_bot(tmp_path, COOLDOWN_SECONDS="0")
    i = interaction()
    asyncio.run(bot.slash_wiki(i, "bmengine"))
    embed = i.response.send_message.await_args.kwargs["embed"]
    assert embed.title == "BmEngine" and "`?introduction` Introduction" in embed.description
    assert "Terminology" not in embed.description


def choices(bot, param, typed="", section=None):
    # "page" and "collection" are the name box with that type picked
    kind = param if param in ("page", "collection") else None
    callback = bot.tree.get_command("wiki")._params["name" if kind else param].autocomplete
    inter = SimpleNamespace(namespace=SimpleNamespace(section=section, type=kind))
    return [(c.name, c.value) for c in asyncio.run(callback(inter, typed))]


def test_wiki_sections(tmp_path):
    bot = make_bot(tmp_path)
    assert [n for n, _ in choices(bot, "section")] == ["General", "BmEngine", "Batman: Arkham Knight"]
    assert choices(bot, "section", "knight") == [("Batman: Arkham Knight", "ak")]


def test_wiki_pages_are_plain_titles_from_one_section(tmp_path):
    bot = make_bot(tmp_path)
    assert choices(bot, "page", "", "general")[:6] == [
        ("Batman: Arkham Modding Wiki", "batman-arkham-modding-wiki"), ("Discord", "discord"),
        ("Who are we?", "who-are-we"), ("Getting Started", "getting-started"),
        ("Installing Mods", "installing-mods"), ("Terminology", "terminology")]
    assert choices(bot, "page", "pose", "ak") == [("Showcase Pose", "showcase-pose")]
    assert choices(bot, "page", "intro", "ak") == [("Physics [Introduction]", "physics-introduction")]
    assert choices(bot, "page", "intro", "bmengine") == [("Introduction", "introduction")]
    rain = dict((v, n) for n, v in choices(bot, "page", "rain", "ak"))
    assert rain == {"meshes-rain": "Rain (Meshes › Concepts)", "knights-shading-rain": "Rain (Knight's Shading › Concepts)"}
    assert len(choices(bot, "page", "", "ak")) == 25
    assert choices(bot, "page", "adding", None) == [("Adding Skins", "adding-skins")]


def test_collections_have_their_own_option(tmp_path):
    bot = make_bot(tmp_path, COOLDOWN_SECONDS="0")
    bot.store.wiki = make_wiki(overrides=CAPE_TABLE)
    assert choices(bot, "collection", "", "ak") == [("Cape (3 pages)", "cape")]
    assert choices(bot, "collection", "", "bmengine") == []
    assert all(v != "cape" for _, v in choices(bot, "page", "", "ak"))
    command = bot.tree.get_command("wiki")
    assert [(p.display_name, p.required) for p in command.parameters] == [
        ("section", True), ("type", True), ("name", False)]
    assert [c.name for c in command._params["kind"].choices] == ["Page", "Collection"]

    def ask(*args):
        i = interaction()
        asyncio.run(bot.slash_wiki(i, *args))
        return i.response.send_message.await_args

    assert ask("ak", "", "cape").kwargs["embed"].title == "Cape"
    assert ask("ak", "", "Cape").kwargs["embed"].title == "Cape"
    both = ask("ak", "terminology", "cape").kwargs["embeds"]
    assert [e.title for e in both] == ["Cape", "Terminology"]
    wrong = ask("bmengine", "", "cape")
    assert wrong.args[0] == "There is no collection like that in BmEngine." and wrong.kwargs["ephemeral"]
    listed = ask("ak").kwargs["embed"].description
    assert listed.startswith("**Collections**\n`?cape` Cape (3 pages)")


def test_reload_is_open_to_everyone_with_a_global_cooldown(tmp_path):
    bot = make_bot(tmp_path)
    bot.store.refresh = AsyncMock(return_value=RefreshResult(True, "Updated."))
    now = [0.0]
    bot.reload_cooldown = Cooldown(bot_module.RELOAD_COOLDOWN, clock=lambda: now[0])
    asyncio.run(bot.slash_reload(interaction(EXPERT)))
    bot.store.refresh.assert_awaited_once_with(force=True)
    now[0] = 18.5
    refused = interaction(BEGINNER)
    asyncio.run(bot.slash_reload(refused))
    assert "42 s" in refused.response.send_message.await_args.args[0]
    assert bot.store.refresh.await_count == 1
    now[0] = 60.0
    asyncio.run(bot.slash_reload(interaction(BEGINNER)))
    assert bot.store.refresh.await_count == 2


@pytest.mark.parametrize("env, expected", [
    ({}, {8: 6, 9: 6, None: 0}), ({"GUILD_IDS": "9"}, {9: 6, None: 0}),
    ({"SYNC_GLOBAL": "true"}, {None: 6, 8: 0, 9: 0}), ({"GUILD_IDS": ""}, {None: 6}),
])
def test_commands_are_synced_to_one_place_only(tmp_path, env, expected):
    bot = make_bot(tmp_path, **env)
    synced = {}

    async def sync(*, guild=None):
        synced[guild.id if guild else None] = len(bot.tree.get_commands(guild=guild))

    bot.tree.sync = sync
    asyncio.run(bot._sync_commands())
    assert synced == expected


def test_one_refused_server_does_not_stop_the_others(tmp_path, caplog):
    bot = make_bot(tmp_path)
    synced = []

    async def sync(*, guild=None):
        if guild and guild.id == 8:
            raise discord.Forbidden(Mock(status=403, reason="no"), "Missing Access")
        synced.append(guild.id if guild else None)

    bot.tree.sync = sync
    asyncio.run(bot._sync_commands())
    assert synced == [9, None]
    assert "to guild 8" in caplog.text


@pytest.mark.parametrize("guild_id, expected", [(8, 1), (9, 1), (10, 0)])
def test_joining_a_listed_server_syncs_it(tmp_path, guild_id, expected):
    bot = make_bot(tmp_path)
    bot.tree.sync = AsyncMock()
    asyncio.run(bot.on_guild_join(SimpleNamespace(id=guild_id)))
    assert bot.tree.sync.await_count == expected


def test_no_pings_and_minimal_intents(tmp_path):
    bot = make_bot(tmp_path)
    assert bot.allowed_mentions.to_dict() == discord.AllowedMentions.none().to_dict()
    assert {name for name, on in bot.intents if on} == {"guilds", "guild_messages", "message_content"} | {
        name for name, on in discord.Intents(guild_messages=True) if on}


def test_heartbeat_only_while_connected(tmp_path, monkeypatch):
    heartbeat = tmp_path / "heartbeat"
    monkeypatch.setattr(bot_module, "HEARTBEAT_FILE", heartbeat)
    bot = make_bot(tmp_path)
    bot.watchdog.beat = Mock()
    bot.beat()
    assert not heartbeat.exists() and not bot.watchdog.beat.called
    asyncio.run(bot.on_resumed())
    assert heartbeat.exists()
    bot.watchdog.beat.assert_called_once_with("heartbeat")
    heartbeat.unlink()
    asyncio.run(bot.on_disconnect())
    bot.beat()
    assert not heartbeat.exists()


@pytest.mark.parametrize("outcome", [RefreshResult(False, "GitHub is down"), RuntimeError("a bug")])
def test_failed_refresh_is_not_a_stall(tmp_path, outcome):
    bot = make_bot(tmp_path)
    bot.store.refresh = AsyncMock(side_effect=[outcome])
    bot.watchdog.beat = Mock()
    asyncio.run(bot.refresh_loop.coro(bot))
    bot.watchdog.beat.assert_called_once_with("refresh")


CAPE_TABLE = ("| Collection | Pages | Description |\n|---|---|---|\n"
              "| cape | Character Meshes, Morphs, Capes | All the cape stuff. |\n")


def test_collection_command(tmp_path):
    bot = make_bot(tmp_path)
    bot.store.wiki = make_wiki(overrides=CAPE_TABLE)
    [sent] = say(bot, message("?cape"))
    embed = sent["embed"]
    assert embed.title == "Cape" and embed.description.startswith("All the cape stuff.\n\n")
    assert embed.description.count("](https://") == 3
    assert "`?cape`" in list_embeds(bot.store.wiki)[0].description


def slash(bot, method, *args):
    inter = interaction()
    asyncio.run(getattr(bot, method)(inter, *args))
    call = inter.response.send_message.await_args
    return call.kwargs.get("embed"), call.args[0] if call.args else None, call.kwargs.get("ephemeral", False)


def dlc_bot(tmp_path):
    from conftest import DLC_PAGE
    from modbot.dlc import DlcList, dlc_pages, parse_dlc
    bot = make_bot(tmp_path, COOLDOWN_SECONDS="0")
    bot.store.dlc = {"ak": DlcList("Batman: Arkham Knight", dlc_pages(bot.store.wiki)["ak"], parse_dlc(DLC_PAGE))}
    return bot


@pytest.mark.parametrize("game", ["ak", "AK", "Batman: Arkham Knight"])
def test_dlc_number_to_name(tmp_path, game):
    embed, _, private = slash(dlc_bot(tmp_path), "slash_dlc", game, "401630")
    assert "`401630` Catwoman's Revenge" in embed.description and not private
    assert "/batman-arkham-knight/useful-knowledge/list-of-dlc-folders)" in embed.description


def test_dlc_name_to_number(tmp_path):
    embed, _, _ = slash(dlc_bot(tmp_path), "slash_dlc", "ak", "red hood")
    assert embed.description.startswith("`313101` Red Hood Story Pack\n")


def test_dlc_all(tmp_path):
    embed, _, _ = slash(dlc_bot(tmp_path), "slash_dlc", "ak", "all")
    assert embed.title == "Batman: Arkham Knight DLC folders" and embed.description.count("\n`") == 40


@pytest.mark.parametrize("game, search, reply", [
    ("ac", "1", "No DLC list for that game. Have: Batman: Arkham Knight."),
    ("ak", "nothing like this", "Nothing in the Batman: Arkham Knight DLC list matches that. Try `all`."),
])
def test_dlc_not_found(tmp_path, game, search, reply):
    embed, text, private = slash(dlc_bot(tmp_path), "slash_dlc", game, search)
    assert embed is None and text == reply and private


def test_dlc_game_choices_show_the_full_name(tmp_path):
    bot = dlc_bot(tmp_path)
    [command] = [c for c in bot.tree.get_commands() if c.name == "dlc"]
    complete = command._params["game"].autocomplete
    for typed in ("", "ak", "arkham kn"):
        choices = asyncio.run(complete(interaction(), typed))
        assert [(c.name, c.value) for c in choices] == [("Batman: Arkham Knight", "ak")]


def test_wiki_type_picker(tmp_path):
    bot = make_bot(tmp_path, COOLDOWN_SECONDS="0")
    bot.store.wiki = make_wiki(overrides=CAPE_TABLE)
    callback = bot.tree.get_command("wiki").callback
    page, collection = (discord.app_commands.Choice(name=n.title(), value=n) for n in ("page", "collection"))

    def run(section, kind, name=""):
        i = interaction()
        asyncio.run(callback(i, section, kind, name))
        return i.response.send_message.await_args

    assert run("ak", page, "showcase-pose").kwargs["embed"].title == "Showcase Pose"
    assert run("ak", collection, "cape").kwargs["embed"].title == "Cape"
    listed = run("ak", collection)
    assert listed.kwargs["embed"].title == "Batman: Arkham Knight collections" and listed.kwargs["ephemeral"]
    assert run("bmengine", collection).args[0] == "BmEngine has no collections yet."
    assert run("ak", page).kwargs["embed"].title == "Batman: Arkham Knight"


def test_help(tmp_path):
    bot = make_bot(tmp_path)
    [sent] = say(bot, message("?help"))
    text = sent["embed"].description
    assert sent["embed"].title == "How to use me"
    assert "`?mesh`" in text and "`/wiki`" in text and "`/dlc`" in text and f"<#{HELP_CHANNEL}>" in text
    assert "(https://wiki.arkhammodding.dev)" in text
    assert len(text.splitlines()) == 7  # 5 lines, blank, wiki link


def test_help_leaves_out_what_is_off(tmp_path):
    bot = make_bot(tmp_path)
    bot.settings.update(9, dlc=False, channels=frozenset())
    text = say(bot, message("?help"))[0]["embed"].description
    assert "/dlc" not in text and "Ask a question" not in text


def test_help_is_not_a_page_name(tmp_path):
    table = "| Page | Extra commands |\n|---|---|\n| Audio | help |"
    wiki = make_wiki(overrides=table)
    assert wiki.lookup("help") == [] and any("'help' cannot be used" in w for w in wiki.warnings)
    assert wiki.suggest("helpp") == "help"


def find_page(bot, text, channel_send=None, user_id=EXPERT):
    inter = interaction(user_id)
    inter.user.display_name = "Helper"
    target = message(text, author=BEGINNER, channel=50)
    if channel_send:
        target.channel.send = channel_send
    asyncio.run(bot.find_page(inter, target))
    return inter, target


def test_find_wiki_page_is_a_right_click_command(tmp_path):
    bot = make_bot(tmp_path)
    command = bot.tree.get_command("Find wiki page", type=discord.AppCommandType.message)
    assert command is not None and command.guild_only


def test_find_wiki_page_replies_to_the_message(tmp_path, caplog):
    bot = make_bot(tmp_path, COOLDOWN_SECONDS="0")
    with caplog.at_level(logging.INFO):
        inter, target = find_page(bot, "my suit slot doesnt show up ingame")  # not phrased as a question
    sent = target.channel.send.await_args.kwargs
    assert sent["reference"].message_id == 100 and "/adding-skins)" in sent["embed"].description
    assert sent["embed"].footer.text == "Suggested by Helper"
    assert inter.followup.send.await_args.args[0] == "Posted under their message."
    assert inter.followup.send.await_args.kwargs["ephemeral"]
    assert "Find wiki page by user 2" in caplog.text and "doesnt show" not in caplog.text


@pytest.mark.parametrize("text, reply", [
    ("lol", "Couldn't find a page that fits that message. Try `/wiki`."),
    ("   ", "That message has no text to go on."),
])
def test_find_wiki_page_nothing(tmp_path, text, reply):
    inter, target = find_page(make_bot(tmp_path, COOLDOWN_SECONDS="0"), text)
    assert inter.response.send_message.await_args.args[0] == reply
    assert inter.response.send_message.await_args.kwargs["ephemeral"]
    target.channel.send.assert_not_awaited()


def test_find_wiki_page_without_permission_shows_it_privately(tmp_path):
    forbidden = AsyncMock(side_effect=discord.Forbidden(Mock(status=403, reason="no"), "Missing Permissions"))
    inter, _ = find_page(make_bot(tmp_path, COOLDOWN_SECONDS="0"), "how do capes work", channel_send=forbidden)
    call = inter.followup.send.await_args
    assert call.args[0].startswith("I can't post in this channel") and call.kwargs["ephemeral"]
    assert "/capes)" in call.kwargs["embed"].description



def click_suggestion(view, label):
    inter = interaction()
    button = next(b for b in view.children if b.label == label)
    asyncio.run(button.callback(inter))
    return inter.response.edit_message.await_args.kwargs


def test_did_you_mean_buttons(tmp_path):
    bot = make_bot(tmp_path)
    msg = message("?mehses")
    [sent] = say(bot, msg)
    view = sent["view"]
    assert sent["content"] == "Did you mean…" and 1 <= len(view.children) <= 3
    assert view.children[0].label == "?meshes"
    assert view.message is msg.channel.send.return_value  # remembered, to drop the buttons later
    edited = click_suggestion(view, "?meshes")
    assert edited["content"] is None and edited["view"] is None and edited["embed"].url == URL


def test_did_you_mean_uses_the_current_wiki(tmp_path):
    bot = make_bot(tmp_path)
    [sent] = say(bot, message("?mehses"))
    bot.store.wiki = make_wiki(summary="* [Other](other.md)\n", siteignore="")
    edited = click_suggestion(sent["view"], "?meshes")
    assert edited["content"] == "`?meshes` isn't on the wiki any more."


def test_did_you_mean_timeout_drops_the_buttons(tmp_path):
    bot = make_bot(tmp_path)
    msg = message("?mehses")
    [sent] = say(bot, msg)
    asyncio.run(sent["view"].on_timeout())
    msg.channel.send.return_value.edit.assert_awaited_with(view=None)


def test_did_you_mean_reserved_words_stay_text(tmp_path):
    [sent] = say(make_bot(tmp_path), message("?wikki"))
    assert sent["content"] == "Did you mean `?wiki`?" and "view" not in sent


def test_up_to_three_buttons(tmp_path):
    bot = make_bot(tmp_path)
    bot.store.wiki = make_wiki(summary="* [Rainy](a.md)\n* [Rains](b.md)\n* [Rainx](c.md)\n* [Rainz](d.md)\n",
                               siteignore="")
    [sent] = say(bot, message("?rainq"))
    assert len(sent["view"].children) == 3
    assert make_wiki().suggestions("xy") == []
