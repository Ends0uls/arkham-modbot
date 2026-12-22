import asyncio
import json
from types import SimpleNamespace

import discord
import pytest
from test_bot import HELP_CHANNEL, QUESTION, interaction, make_bot, message, say

from modbot.settings import GuildSettings, SettingsStore

GUILD = 9


def setup_command(bot, name):
    return bot.tree.get_command("setup").get_command(name).callback


def run(bot, name, *args, **kwargs):
    inter = interaction()
    asyncio.run(setup_command(bot, name)(inter, *args, **kwargs))
    call = inter.response.send_message.await_args
    assert call.kwargs["ephemeral"]
    return call.args[0], call.kwargs["embed"].description


def test_setup_is_for_server_managers_only(tmp_path):
    group = make_bot(tmp_path).tree.get_command("setup")
    assert group.default_permissions == discord.Permissions(manage_guild=True) and group.guild_only
    assert {c.name for c in group.commands} == {"show", "add-channel", "remove-channel", "feature", "limits", "reset"}


def test_show_marks_defaults(tmp_path):
    _, text = run(make_bot(tmp_path), "show")
    assert f"**Auto-answer channels:** <#{HELP_CHANNEL}> *(default)*" in text
    assert "**/dlc:** on *(default)*" in text


def test_channels(tmp_path):
    bot = make_bot(tmp_path)
    reply, text = run(bot, "add-channel", SimpleNamespace(id=70))
    assert reply == "Saved." and f"<#{HELP_CHANNEL}>, <#70>" in text and "channels:** <#60>, <#70>\n" in text
    assert len(say(bot, message(QUESTION, channel=70))) == 1
    run(bot, "remove-channel", SimpleNamespace(id=HELP_CHANNEL))
    assert say(bot, message(QUESTION, channel=HELP_CHANNEL, author=4)) == []


def test_other_servers_keep_the_defaults(tmp_path):
    bot = make_bot(tmp_path)
    run(bot, "remove-channel", SimpleNamespace(id=HELP_CHANNEL))
    assert bot.settings.get(GUILD).channels == frozenset()
    assert bot.settings.get(1234).channels == {HELP_CHANNEL}


@pytest.mark.parametrize("feature, text", [("commands", "?mesh"), ("auto_reply", QUESTION)])
def test_features_off(tmp_path, feature, text):
    bot = make_bot(tmp_path)
    reply, shown = run(bot, "feature", discord.app_commands.Choice(name=feature, value=feature), False)
    assert reply == "Saved." and ":** off\n" in shown
    assert say(bot, message(text, channel=HELP_CHANNEL)) == []


def test_dlc_off(tmp_path):
    bot = make_bot(tmp_path)
    run(bot, "feature", discord.app_commands.Choice(name="dlc", value="dlc"), False)
    inter = interaction()
    asyncio.run(bot.slash_dlc(inter, "ak", "1"))
    assert inter.response.send_message.await_args.args[0] == "/dlc is turned off on this server."


def test_limits(tmp_path):
    bot = make_bot(tmp_path)
    _, text = run(bot, "limits", min_score=0.9, user_cooldown=0)
    assert "**Score needed to answer:** 0.9\n" in text and "**Command cooldown per person:** 0 s\n" in text
    assert "60 s *(default)*" in text  # answer cooldown untouched
    assert len(say(bot, message("?mesh"))) == 1 and len(say(bot, message("?mesh"))) == 1  # no cooldown now
    assert say(bot, message("How do fresnel ramps work?", channel=HELP_CHANNEL)) == []  # too picky now
    reply, _ = run(bot, "limits")
    assert reply == "Nothing to change, fill in at least one option."


def test_reset(tmp_path):
    bot = make_bot(tmp_path)
    run(bot, "limits", min_score=0.9)
    reply, text = run(bot, "reset")
    assert reply == "Back to the defaults." and "0.65 *(default)*" in text


def test_settings_survive_a_restart(tmp_path):
    bot = make_bot(tmp_path)
    run(bot, "add-channel", SimpleNamespace(id=70))
    run(bot, "feature", discord.app_commands.Choice(name="dlc", value="dlc"), False)
    again = make_bot(tmp_path)
    assert again.settings.get(GUILD).channels == {HELP_CHANNEL, 70} and not again.settings.get(GUILD).dlc


def test_broken_settings_file_is_ignored(tmp_path, caplog):
    path = tmp_path / "settings.json"
    defaults = GuildSettings(frozenset(), 0.65, 60, 3)
    for junk in ("{nope", json.dumps({"guilds": {"1": {"min_score": "x", "dlc": False}}})):
        path.write_text(junk)
        store = SettingsStore(path, defaults)
        store.load()
        assert store.get(1) == defaults
    path.write_text(json.dumps({"guilds": {"1": {"dlc": False, "unknown": 1}}}))
    store = SettingsStore(path, defaults)
    store.load()
    assert store.get(1).dlc is False
