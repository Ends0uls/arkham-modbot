import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest
from test_bot import HELP_CHANNEL, QUESTION, make_bot, message, say

from modbot.settings import GuildSettings, SettingsStore
from modbot.setup_menu import SetupDraft, SetupView, parse_score, parse_seconds

GUILD, OWNER = 9, 2
DEFAULTS = GuildSettings(frozenset({HELP_CHANNEL}), 0.65, 60, 3)


def store(tmp_path):
    return SettingsStore(tmp_path / "settings.json", DEFAULTS)


def no_problems(_):
    return []


def clicker(user=OWNER):
    return SimpleNamespace(user=SimpleNamespace(id=user), guild_id=GUILD,
                           response=AsyncMock(), followup=AsyncMock())


def menu(tmp_path, settings=None, problems=no_problems, explain=lambda text, s: f"explained {text}", done=True):
    # done: the server already went through the walkthrough
    settings = settings or store(tmp_path)
    if done and settings.last_change(GUILD) is None:
        settings.update(GUILD, by=OWNER)

    async def make():
        return SetupView(SetupDraft(settings, GUILD), OWNER, problems, explain)
    return asyncio.run(make())


def find(view, kind=None, label=None, placeholder=None):
    for item in view.children:
        if kind and isinstance(item, kind) and (placeholder is None or item.placeholder.startswith(placeholder)):
            return item
        if label and getattr(item, "label", None) == label:
            return item
    raise LookupError(label or placeholder)


def click(view, label, user=OWNER):
    inter = clicker(user)
    asyncio.run(find(view, label=label).callback(inter))
    return inter


def choose(view, placeholder, values, kind=discord.ui.Select):
    select = find(view, kind, placeholder=placeholder)
    select._values = values
    inter = clicker()
    asyncio.run(select.callback(inter))
    return inter


def shown(inter):
    return inter.response.edit_message.await_args.kwargs


# the command


def test_setup_is_one_command_for_server_managers(tmp_path):
    command = make_bot(tmp_path).tree.get_command("setup")
    assert isinstance(command, discord.app_commands.Command)
    assert command.default_permissions == discord.Permissions(manage_guild=True) and command.guild_only


def test_setup_opens_a_private_menu(tmp_path):
    bot = make_bot(tmp_path)
    inter = clicker()
    inter.guild = None
    asyncio.run(bot.open_setup(inter))
    sent = inter.response.send_message.await_args.kwargs
    assert sent["ephemeral"] and isinstance(sent["view"], SetupView)
    assert sent["embed"].title == "Set up the bot · 1/3"
    bot.settings.update(GUILD, by=OWNER)
    asyncio.run(bot.open_setup(inter))
    assert inter.response.send_message.await_args.kwargs["embed"].title == "Bot settings"


# the draft


def test_nothing_is_saved_until_save(tmp_path):
    settings = store(tmp_path)
    draft = SetupDraft(settings, GUILD)
    draft.set(dlc=False, channels=frozenset({1, 2}))
    assert draft.dirty and settings.get(GUILD).dlc
    assert draft.save(OWNER) == {"dlc": False, "channels": frozenset({1, 2})}
    assert not draft.dirty and not settings.get(GUILD).dlc
    assert settings.last_change(GUILD)[0] == OWNER


def test_two_menus_dont_undo_each_other(tmp_path):
    settings = store(tmp_path)
    first, second = SetupDraft(settings, GUILD), SetupDraft(settings, GUILD)
    first.set(dlc=False)
    second.set(min_score=0.9)
    first.save(1)
    second.save(2)
    assert not settings.get(GUILD).dlc and settings.get(GUILD).min_score == 0.9


def test_picking_the_default_again_follows_env(tmp_path):
    settings = store(tmp_path)
    draft = SetupDraft(settings, GUILD)
    draft.set(min_score=0.9)
    draft.save(OWNER)
    draft.set(min_score=0.65)
    draft.save(OWNER)
    assert settings.changed(GUILD) == set()


def test_discard_and_reset(tmp_path):
    settings = store(tmp_path)
    draft = SetupDraft(settings, GUILD)
    draft.set(dlc=False)
    draft.discard()
    assert not draft.dirty and draft.draft.dlc
    draft.set(commands=False)
    draft.save(OWNER)
    draft.reset(OWNER)
    assert settings.get(GUILD) == DEFAULTS


def test_embed_marks(tmp_path):
    settings = store(tmp_path)
    draft = SetupDraft(settings, GUILD)
    text = draft.embed(no_problems).description
    assert "**Pickiness:** Normal (0.65) *(default)*" in text and "Last changed" not in text
    draft.set(answer_cooldown=300, channels=frozenset({HELP_CHANNEL, 70}))
    text = draft.embed(lambda c: ["Send Messages"] if c == 70 else []).description
    assert "**Auto-answer cooldown:** 5 min per channel ✏️" in text
    assert "⚠️ <#70>: missing Send Messages" in text and f"⚠️ <#{HELP_CHANNEL}>" not in text
    assert "Unsaved changes" in text
    draft.save(OWNER)
    text = draft.embed(no_problems).description
    assert "5 min per channel\n" in text and "Unsaved" not in text and f"Last changed by <@{OWNER}> <t:" in text


@pytest.mark.parametrize("text, value", [("30", 30), ("30s", 30), ("5m", 300), ("2 min", 120), ("0", 0)])
def test_parse_seconds(text, value):
    assert parse_seconds(text) == value


@pytest.mark.parametrize("text", ["", "abc", "-5", "999999", "5h"])
def test_parse_seconds_rejects(text):
    with pytest.raises(ValueError):
        parse_seconds(text)


def test_parse_score():
    assert parse_score("0,7") == 0.7 and parse_score(" 1 ") == 1
    for bad in ("0", "1.5", "x"):
        with pytest.raises(ValueError):
            parse_score(bad)


# the menu


def test_main_page_layout(tmp_path):
    view = menu(tmp_path)
    channels = find(view, discord.ui.ChannelSelect)
    assert [d.id for d in channels.default_values] == [HELP_CHANNEL] and channels.max_values == 25
    assert discord.ChannelType.forum in channels.channel_types
    features = find(view, discord.ui.Select, placeholder="Features")
    assert [(o.label, o.default) for o in features.options] == [
        ("?commands", True), ("auto-answers", True), ("/dlc", True)]
    assert find(view, label="Save").disabled and find(view, label="Discard").disabled
    assert len(view.children) == 7


def test_picking_marks_unsaved_and_save_saves(tmp_path):
    settings = store(tmp_path)
    view = menu(tmp_path, settings)
    inter = choose(view, "Features", ["commands", "auto_reply"])
    assert "/dlc ❌" in shown(inter)["embed"].description and not find(view, label="Save").disabled
    assert settings.get(GUILD).dlc  # not yet
    choose(view, "Auto-answer channels", [SimpleNamespace(id=70)], discord.ui.ChannelSelect)
    inter = click(view, "Save")
    assert shown(inter)["content"] == "Saved."
    assert not settings.get(GUILD).dlc and settings.get(GUILD).channels == {70}


def test_discard_button(tmp_path):
    settings = store(tmp_path)
    view = menu(tmp_path, settings)
    choose(view, "Features", [])
    inter = click(view, "Discard")
    assert shown(inter)["content"] == "Changes thrown away." and settings.get(GUILD) == DEFAULTS
    assert "?commands ✅" in shown(inter)["embed"].description


def test_limits_page(tmp_path):
    settings = store(tmp_path)
    view = menu(tmp_path, settings)
    click(view, "Limits ›")
    pick = find(view, discord.ui.Select, placeholder="Pickiness")
    assert [o.label for o in pick.options] == [
        "Relaxed (0.5)", "Normal (0.65)", "Strict (0.8)", "Very strict (0.9)", "Custom…"]
    assert [o.label for o in pick.options if o.default] == ["Normal (0.65)"]
    choose(view, "Pickiness", ["0.8"])
    choose(view, "Auto-answer cooldown", ["300.0"])
    click(view, "Save")
    assert settings.get(GUILD).min_score == 0.8 and settings.get(GUILD).answer_cooldown == 300
    click(view, "‹ Channels & features")
    assert find(view, discord.ui.ChannelSelect)


def test_custom_value(tmp_path):
    view = menu(tmp_path)
    click(view, "Limits ›")
    inter = choose(view, "Command cooldown", ["custom"])
    modal = inter.response.send_modal.await_args.args[0]
    modal.field._value = "nope"
    submit = clicker()
    asyncio.run(modal.on_submit(submit))
    assert "seconds" in submit.response.send_message.await_args.args[0]
    modal.field._value = "45"
    asyncio.run(modal.on_submit(submit))
    assert view.draft.draft.user_cooldown == 45
    labels = [o.label for o in find(view, discord.ui.Select, placeholder="Command cooldown").options]
    assert "Custom: 45 s per person" in labels


def test_reset_asks_first(tmp_path):
    settings = store(tmp_path)
    settings.update(GUILD, by=OWNER, dlc=False)
    view = menu(tmp_path, settings)
    inter = click(view, "Reset…")
    assert "Reset everything" in shown(inter)["content"] and len(view.children) == 2
    click(view, "No")
    assert not settings.get(GUILD).dlc and find(view, discord.ui.ChannelSelect)
    click(view, "Reset…")
    inter = click(view, "Yes, reset everything")
    assert shown(inter)["content"] == "Back to the defaults." and settings.get(GUILD).dlc


def test_test_a_question(tmp_path):
    view = menu(tmp_path)
    inter = click(view, "Test a question")
    modal = inter.response.send_modal.await_args.args[0]
    modal.question._value = "how?"
    submit = clicker()
    asyncio.run(modal.on_submit(submit))
    assert submit.response.send_message.await_args.args[0] == "explained how?"
    assert submit.response.send_message.await_args.kwargs["ephemeral"]


def test_only_the_owner_can_click(tmp_path):
    view = menu(tmp_path)
    inter = clicker(user=99)
    assert asyncio.run(view.interaction_check(inter)) is False


def test_closes_on_timeout(tmp_path):
    view = menu(tmp_path)
    view.opened = SimpleNamespace(edit_original_response=AsyncMock())
    view.draft.set(dlc=False)
    asyncio.run(view.on_timeout())
    kwargs = view.opened.edit_original_response.await_args.kwargs
    assert "Unsaved changes were thrown away" in kwargs["content"] and kwargs["view"] is None


# what the bot does with it


def test_explain(tmp_path):
    bot = make_bot(tmp_path)
    s = bot.settings.get(GUILD)
    assert bot.explain(QUESTION, s).startswith("It would answer with:\n- [Adding Skins](")
    assert "wouldn't answer, nothing scores 0.99" in bot.explain(QUESTION, GuildSettings(frozenset(), 0.99, 0, 0))
    assert bot.explain("lol nice suit", s).startswith("Not a question")
    assert "off topic" in bot.explain("How do I unlock the 2008 suit?", s)
    off = GuildSettings(frozenset(), 0.65, 0, 0, auto_reply=False)
    assert "Auto-answers are off" in bot.explain(QUESTION, off)


def test_saved_settings_change_what_the_bot_does(tmp_path):
    bot = make_bot(tmp_path)
    bot.settings.update(GUILD, by=OWNER, channels=frozenset({70}), commands=False)
    assert say(bot, message("?mesh")) == []
    assert len(say(bot, message(QUESTION, channel=70))) == 1
    assert say(bot, message(QUESTION, channel=HELP_CHANNEL, author=4)) == []
    assert bot.settings.get(1234).channels == {HELP_CHANNEL}  # other servers untouched


def test_dlc_off(tmp_path):
    bot = make_bot(tmp_path)
    bot.settings.update(GUILD, dlc=False)
    inter = clicker()
    asyncio.run(bot.slash_dlc(inter, "ak", "1"))
    assert inter.response.send_message.await_args.args[0] == "/dlc is turned off on this server."


def test_settings_survive_a_restart(tmp_path):
    make_bot(tmp_path).settings.update(GUILD, by=OWNER, channels=frozenset({70}), dlc=False)
    again = make_bot(tmp_path).settings
    assert again.get(GUILD).channels == {70} and not again.get(GUILD).dlc and again.last_change(GUILD)[0] == OWNER


def test_broken_settings_file_is_ignored(tmp_path):
    path = tmp_path / "settings.json"
    for junk in ("{nope", json.dumps({"guilds": {"1": {"min_score": "x", "dlc": False}}})):
        path.write_text(junk)
        settings = SettingsStore(path, DEFAULTS)
        settings.load()
        assert settings.get(1) == DEFAULTS
    path.write_text(json.dumps({"guilds": {"1": {"dlc": False, "unknown": 1}}}))
    settings = SettingsStore(path, DEFAULTS)
    settings.load()
    assert settings.get(1).dlc is False and settings.last_change(1) is None


def test_channel_problems():
    from modbot.setup_menu import channel_problems
    me = object()
    perms = discord.Permissions(view_channel=True, read_message_history=True)
    text = SimpleNamespace(permissions_for=lambda m: perms)
    guild = SimpleNamespace(me=me, get_channel=lambda c: text if c == 1 else None)
    assert channel_problems(guild, 1) == ["Send Messages", "Embed Links"]
    assert channel_problems(guild, 2) == ["the channel is gone"]


# first-time walkthrough


def walkthrough(tmp_path):
    settings = store(tmp_path)
    return settings, menu(tmp_path, settings, explain=lambda text, s: f"would answer {text} with {sorted(s.channels)}",
                          done=False)


def test_first_setup_is_a_walkthrough(tmp_path):
    settings, view = walkthrough(tmp_path)
    assert view.page == "step1" and view.embed().title == "Set up the bot · 1/3"
    assert [getattr(i, "label", None) for i in view.children] == [None, "Next ›", "Skip, show all settings"]
    choose(view, "Auto-answer channels", [SimpleNamespace(id=70)], discord.ui.ChannelSelect)
    inter = click(view, "Next ›")
    assert shown(inter)["embed"].title == "Set up the bot · 2/3"
    choose(view, "Features", ["commands", "auto_reply"])
    inter = click(view, "Next ›")
    text = shown(inter)["embed"].description
    assert "**Channels:** <#70>" in text and "**On:** ?commands, auto-answers" in text
    assert settings.get(GUILD) == DEFAULTS  # nothing saved yet

    test = click(view, "Test a question").response.send_modal.await_args.args[0]
    test.question._value = "how?"
    submit = clicker()
    asyncio.run(test.on_submit(submit))
    assert submit.response.send_message.await_args.args[0] == "would answer how? with [70]"  # uses the picks

    inter = click(view, "Finish")
    assert shown(inter)["content"].startswith("All set!") and view.page == "main"
    assert settings.get(GUILD).channels == {70} and not settings.get(GUILD).dlc
    assert menu(tmp_path, settings).page == "main"  # only the first time


def test_walkthrough_back(tmp_path):
    _, view = walkthrough(tmp_path)
    click(view, "Next ›")
    click(view, "Next ›")
    inter = click(view, "‹ Back")
    assert shown(inter)["embed"].title == "Set up the bot · 2/3"
    click(view, "‹ Back")
    assert view.page == "step1"


def test_walkthrough_warns_about_permissions(tmp_path):
    settings = store(tmp_path)
    view = menu(tmp_path, settings, problems=lambda c: ["Embed Links"], done=False)
    choose(view, "Auto-answer channels", [SimpleNamespace(id=70)], discord.ui.ChannelSelect)
    assert "⚠️ <#70>: missing Embed Links" in view.embed().description


def test_finishing_with_no_changes_still_counts(tmp_path):
    settings, view = walkthrough(tmp_path)
    click(view, "Next ›")
    click(view, "Next ›")
    click(view, "Finish")
    assert settings.get(GUILD) == DEFAULTS and settings.last_change(GUILD)[0] == OWNER
    assert menu(tmp_path, settings).page == "main"


def test_skip_keeps_the_picks_unsaved(tmp_path):
    settings, view = walkthrough(tmp_path)
    choose(view, "Auto-answer channels", [SimpleNamespace(id=70)], discord.ui.ChannelSelect)
    inter = click(view, "Skip, show all settings")
    assert "Nothing is saved until you press Save" in shown(inter)["content"] and view.page == "main"
    assert "Unsaved changes" in shown(inter)["embed"].description
    assert settings.get(GUILD) == DEFAULTS
    assert menu(tmp_path, settings, done=False).page == "step1"  # not done yet, so it comes back
