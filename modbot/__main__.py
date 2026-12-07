import asyncio
import logging
import os
import signal
import sys

import aiohttp
import discord

from .bot import ModBot
from .config import Config, ConfigError, load_config
from .store import WikiStore

log = logging.getLogger("modbot")


async def run(config: Config) -> int:
    bot = ModBot(config, WikiStore(config.source_url, config.overrides_path, config.wiki_url, config.cache_dir))
    log.info("Page list: %s/Pages/SUMMARY.md", config.source_url)
    async with bot:
        main_task = asyncio.current_task()
        stopping = False

        def stop() -> None:
            nonlocal stopping
            stopping = True
            main_task.cancel()

        for sig in (signal.SIGTERM, signal.SIGINT):
            asyncio.get_running_loop().add_signal_handler(sig, stop)
        try:
            await bot.start(config.token)
        except asyncio.CancelledError:
            if not stopping:
                raise
            main_task.uncancel()
            log.info("Stopping")
            return 0
        except discord.LoginFailure:
            log.critical("Discord rejected the token. Check DISCORD_TOKEN in .env")
        except discord.PrivilegedIntentsRequired:
            log.critical("The Message Content intent is off. Enable it in the Discord developer "
                         "portal: your application > Bot > Privileged Gateway Intents")
        except (aiohttp.ClientError, discord.DiscordException, OSError) as exc:
            log.critical("Could not connect to Discord: %s: %s", type(exc).__name__, exc)
    return 1


def main() -> int:
    try:
        config = load_config(os.environ)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    # The libraries stay at INFO even when LOG_LEVEL=DEBUG: their debug output
    # includes full gateway and HTTP payloads.
    discord.utils.setup_logging(level=max(logging.INFO, logging.getLevelName(config.log_level)), root=True)
    logging.getLogger("modbot").setLevel(config.log_level)
    return asyncio.run(run(config))


if __name__ == "__main__":
    sys.exit(main())
