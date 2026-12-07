"""Settings from environment variables. See .env.example."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    token: str = field(repr=False)
    guild_ids: frozenset[int]
    sync_global: bool
    source_url: str
    overrides_path: str
    wiki_url: str
    refresh_minutes: float
    cooldown_seconds: float
    auto_reply_channel_ids: frozenset[int]
    auto_reply_min_score: float
    auto_reply_cooldown_seconds: float
    cache_dir: Path
    log_level: str


def load_config(env: Mapping[str, str]) -> Config:
    def get(name: str, default: str = "") -> str:
        return env.get(name, "").strip() or default

    def ids(name: str) -> frozenset[int]:
        try:
            return frozenset(int(part) for part in get(name).replace(",", " ").split())
        except ValueError:
            raise ConfigError(f"{name} must be numeric Discord IDs separated by commas") from None

    def number(name: str, default: str, minimum: float, maximum: float = 86400) -> float:
        try:
            value = float(get(name, default))
        except ValueError:
            raise ConfigError(f"{name} must be a number") from None
        if not minimum <= value <= maximum:
            raise ConfigError(f"{name} must be between {minimum:g} and {maximum:g}")
        return value

    token = get("DISCORD_TOKEN")
    if not token:
        raise ConfigError("DISCORD_TOKEN is not set")
    guild_ids = ids("GUILD_IDS") | ids("GUILD_ID")  # GUILD_ID: the old name, still accepted
    sync_global = get("SYNC_GLOBAL", "false").lower() in {"1", "true", "yes", "on"}
    if not guild_ids and not sync_global:
        raise ConfigError("Set GUILD_IDS, or SYNC_GLOBAL=true")
    log_level = get("LOG_LEVEL", "INFO").upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigError("LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR")

    wiki_url = get("WIKI_URL", "https://wiki.arkhammodding.dev").rstrip("/")
    if not wiki_url.startswith("https://"):
        raise ConfigError("WIKI_URL must start with https://")
    overrides_path = get("OVERRIDES_PATH", "Pages/bot-commands.md").strip("/")
    if not overrides_path.startswith("Pages/") or not overrides_path.endswith(".md"):
        raise ConfigError("OVERRIDES_PATH must be a .md file under Pages/")
    repo = get("GUIDES_REPO", "TheDoctor15/Batman-Arkham-Modding-Wiki").strip("/")
    branch = get("GUIDES_BRANCH", "main").strip("/")
    return Config(
        token=token,
        guild_ids=guild_ids,
        sync_global=sync_global,
        source_url=f"https://raw.githubusercontent.com/{quote(repo)}/{quote(branch)}",
        overrides_path=overrides_path,
        wiki_url=wiki_url,
        refresh_minutes=number("REFRESH_MINUTES", "5", 1),
        cooldown_seconds=number("COOLDOWN_SECONDS", "3", 0),
        auto_reply_channel_ids=ids("AUTO_REPLY_CHANNEL_IDS"),
        auto_reply_min_score=number("AUTO_REPLY_MIN_SCORE", "0.65", 0.1, 1),
        auto_reply_cooldown_seconds=number("AUTO_REPLY_COOLDOWN_SECONDS", "60", 0),
        cache_dir=Path(get("CACHE_DIR", "/cache")),
        log_level=log_level,
    )
