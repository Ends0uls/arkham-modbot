import pytest

from modbot.config import ConfigError, load_config

MINIMAL = {"DISCORD_TOKEN": "secret-token", "GUILD_IDS": "1"}


def test_defaults():
    config = load_config({**MINIMAL, "AUTO_REPLY_CHANNEL_IDS": "", "REFRESH_MINUTES": ""})
    assert config.source_url == "https://raw.githubusercontent.com/TheDoctor15/Batman-Arkham-Modding-Wiki/main"
    assert config.overrides_path == "Pages/bot-commands.md"
    assert config.wiki_url == "https://wiki.arkhammodding.dev"
    assert config.refresh_minutes == 5
    assert config.auto_reply_channel_ids == frozenset()
    assert "secret-token" not in repr(config)


@pytest.mark.parametrize("env, expected", [
    ({"GUILD_IDS": "1"}, {1}), ({"GUILD_IDS": "1, 2,2,"}, {1, 2}), ({"GUILD_ID": "3"}, {3}), ({"GUILD_ID": "3,4"}, {3, 4}),
])
def test_guild_list(env, expected):
    assert load_config({"DISCORD_TOKEN": "x", **env}).guild_ids == expected


def test_no_guilds_means_everywhere():
    config = load_config({"DISCORD_TOKEN": "x"})
    assert config.sync_global and config.guild_ids == frozenset()
    assert not load_config(MINIMAL).sync_global


def test_channel_list():
    assert load_config({**MINIMAL, "AUTO_REPLY_CHANNEL_IDS": "1, 2,3"}).auto_reply_channel_ids == {1, 2, 3}


@pytest.mark.parametrize("change", [
    {"DISCORD_TOKEN": ""}, {"GUILD_IDS": "x"}, {"GUILD_IDS": "1,x"},
    {"AUTO_REPLY_CHANNEL_IDS": "#help"}, {"AUTO_REPLY_MIN_SCORE": "65"}, {"AUTO_REPLY_MIN_SCORE": "0"},
    {"REFRESH_MINUTES": "0"}, {"REFRESH_MINUTES": "nan"}, {"COOLDOWN_SECONDS": "-1"}, {"LOG_LEVEL": "LOUD"},
    {"WIKI_URL": "http://x"}, {"OVERRIDES_PATH": "bot.md"}, {"OVERRIDES_PATH": "Pages/bot.yml"},
])
def test_errors(change):
    with pytest.raises(ConfigError) as error:
        load_config({**MINIMAL, **change})
    assert "secret-token" not in str(error.value)
