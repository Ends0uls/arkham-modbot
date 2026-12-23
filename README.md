# modbot

Discord bot for the [Batman: Arkham Modding Wiki](https://wiki.arkhammodding.dev). Someone asks how meshes work, you reply with `?mesh`, they get the page.

Commands come straight from the wiki's `SUMMARY.md`, so adding a page to the wiki adds a command. Nothing to maintain here.

## Commands

| | |
| --- | --- |
| `?mesh` | link a page. Use it as a reply and the bot answers that person instead of you. Typos get "Did you mean" buttons |
| `?help` | short how-to, only mentions what's on in that server |
| `?wiki`, `?guides` | list everything |
| `/wiki <section> <type> [name]` | pick a section, Page or Collection, then which one. Leave the name empty for the list |
| `/wikilist` | list everything, only you see it |
| `/wikireload` | check the wiki for changes now (60s cooldown, shared) |
| `/dlc` | DLC folder number to name and back, `all` lists them |
| Right-click a message → Apps → **Find wiki page** | replies to that message with the best matching pages. Handy for helpers, it doesn't need the message to be a question |
| `/setup` | settings menu for this server, see below. Only for people with Manage Server |

Titles get slugified (`Adding Skins` is `?adding-skins`), singular and plural both work, and so do most keywords (`?lod`, `?pose`, `?install`). Put the section in front if you need to be specific: `?ak-meshes`. If something matches more than one page you get a list.

To see every command and what clashes:

```sh
docker compose run --rm modbot python -m modbot.listing
```

Pages hidden in `.siteignore` are skipped. `hidden: true` in a page's front matter isn't, since that doesn't show up in `SUMMARY.md`.

Wiki changes take up to 10 minutes or so (5 min polling plus GitHub's own cache, which `/wikireload` can't skip either). If GitHub is down it keeps using the last good copy.

## Auto replies

In the channels picked in `/setup` (or `AUTO_REPLY_CHANNEL_IDS` as the default) it also picks up normal questions like "How do I make a new suit slot?" and links up to 3 pages. It's just word matching with some synonyms, so it'll miss things.

Everything that looks like a question gets logged with its top 3 scores, answered or not. You get a link instead of the message text:

```
Question https://discord.com/channels/...: answered | adding-skins 0.95, skin-showcase 0.60
Question https://discord.com/channels/...: not answered (score too low) | capes 0.55
```

`docker compose logs | grep "not answered"` shows the near misses. If it misses obvious ones, add trigger phrases (below) or synonyms in `modbot/synonyms.py` (needs a rebuild). Too chatty? Raise the pickiness in `/setup`, and use its Test button to try questions.

## Extra commands

Optional. Wiki editors can add a `Pages/bot-commands.md` with a table like this, in GitBook or by hand:

| Page | Extra commands | Trigger phrases |
| --- | --- | --- |
| [Adding Skins](https://wiki.arkhammodding.dev/batman-arkham-knight/adding-skins) | suit, slot | add a character variant |

These win over the generated ones. Broken rows get skipped, `/wikireload` tells you which. There's a full example in [`examples/`](examples/bot-commands.md).

### Collections

Same page, second table. `?cape` then posts all three pages in one embed, with the description on top:

| Collection | Title | Pages | Description |
| --- | --- | --- | --- |
| cape | Capes | [Character Meshes](…), [Displacement/Morphs](…), [Capes](…) | Mesh, morphs and shading for a custom cape. |

In `/wiki` (type Collection) it shows up under the section its pages are in (`cape` is under Batman: Arkham Knight), General if they're spread out. Add a `Section` column (`AK`, or the full name) to put it somewhere else. Title, Description and Section are all optional. Pages can be links or plain titles/commands, comma separated. A collection beats a page with the same name, so `cape` also takes `?capes` and that page moves to `?ak-capes`.

GitBook adds new pages to `SUMMARY.md`, so put `bot-commands.md` in `.siteignore` if you don't want it on the site. The bot reads it either way.

## /dlc

`/dlc game:Batman: Arkham Knight search:401630` gives the name, `search:red hood` gives the folder number, `search:all` (or leave it out) lists the lot.

It reads the "List of DLC folders" page in each game's section of the wiki, so it only knows Arkham Knight right now. Add the same kind of page (a table, number first, then name) for another game and it shows up after the next refresh.

## /setup

Server owners set the bot up from Discord, no `.env` editing. The first `/setup` in a server walks through it in three steps (channels, features, test a question, Finish). After that `/setup` opens a menu only they can see:

- **Channels & features:** pick the auto-answer channels (several at once, forum channels work) and which features are on: `?commands`, auto-answers, `/dlc`
- **Limits ›:** pickiness and both cooldowns, from presets or "Custom…" to type a value
- **Save / Discard:** nothing changes until Save. The menu marks unsaved bits with ✏️ and untouched ones with *(default)*
- **Test a question:** type a question and see what the bot would answer, with scores. Nothing gets posted
- **Reset…:** back to the defaults, asks first

It warns (⚠️) when the bot is missing permissions in a picked channel, and shows who changed things last. The menu closes after 14 minutes, unsaved changes go with it.

Only people with Manage Server can use it. To let other roles in: Server Settings > Integrations > the bot > `/setup`.

Each server has its own settings, saved in the cache volume, so they survive rebuilds. Whatever a server hasn't changed comes from `.env`.

## Setup

1. Make an app at <https://discord.com/developers/applications>.
2. **Bot** page: reset the token and copy it. That's the one you want, not the client secret under OAuth2.
3. Same page: turn on **Message Content Intent**. The bot won't start without it.
4. Invite it (app ID is under General Information):

   ```
   https://discord.com/oauth2/authorize?client_id=YOUR_APP_ID&scope=bot+applications.commands&permissions=84992
   ```

   That's View Channel, Send Messages, Embed Links and Read Message History. Use `274877991936` if it should work in threads and forums too.

5. Run it:

   ```sh
   git clone https://github.com/Ends0uls/modbot.git ~/modbot
   cd ~/modbot
   cp .env.example .env
   chmod 600 .env
   nano .env
   docker compose up -d --build
   docker compose logs -f
   ```

You want to see `Connected as ...` in the log, and `healthy` in `docker compose ps` after a minute.

For server and channel IDs, turn on Developer Mode in Discord and right-click > Copy ID.

## Config

Everything's in `.env`. Run `docker compose up -d` after changing it, `restart` doesn't reload it.

| Variable | Default | |
| --- | --- | --- |
| `DISCORD_TOKEN` | | required |
| `GUILD_IDS` | | only register slash commands in these servers, comma-separated. Empty = every server the bot is in |
| `SYNC_GLOBAL` | `false` | register everywhere even when `GUILD_IDS` is set |
| `AUTO_REPLY_CHANNEL_IDS` | | default auto-answer channels, comma-separated, any server. Includes their threads. Empty = off |
| `AUTO_REPLY_MIN_SCORE` | `0.65` | 0.1 to 1 |
| `AUTO_REPLY_COOLDOWN_SECONDS` | `60` | per channel |
| `GUIDES_REPO` | `TheDoctor15/Batman-Arkham-Modding-Wiki` | has to be public |
| `GUIDES_BRANCH` | `main` | |
| `WIKI_URL` | `https://wiki.arkhammodding.dev` | |
| `OVERRIDES_PATH` | `Pages/bot-commands.md` | |
| `REFRESH_MINUTES` | `5` | minimum 1 |
| `COOLDOWN_SECONDS` | `3` | per user, 0 = off |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

## Updating

`./update.sh` shows the incoming diff, asks, then pulls and rebuilds.

## If it breaks

Docker doesn't restart unhealthy containers, so the bot exits on its own (code 70) if it hangs or loses Discord for 10 minutes, or if the refresh loop stops for 20. Compose brings it back up. If you keep seeing `No sign of life from the ... loop`, check the network.

- `Discord rejected the token`: wrong token, see step 2
- `The Message Content intent is off`: step 3
- `Could not sync slash commands`: wrong ID in `GUILD_IDS`, or the bot isn't in that server
- `Pages/SUMMARY.md does not exist`: check `GUIDES_REPO` and `GUIDES_BRANCH`
- `Missing permissions to answer in channel`: channel overrides, probably

## Tests

```sh
docker build --target test -t modbot:test .
docker run --rm modbot:test
```

`tests/fixtures` has a real copy of the wiki's `SUMMARY.md`. URLs follow the wiki's `Builder/build.py`, so if that changes, `page_url` in `modbot/wiki.py` has to as well. Its `slug-map.json` and `sitemap-pages.xml` overrides aren't supported, the wiki doesn't use them.
