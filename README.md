# modbot

A Discord bot that links pages of the [Batman: Arkham Modding Wiki](https://wiki.arkhammodding.dev).
Someone asks how meshes work, you reply to them with `?mesh`, and the bot answers them with the page.

Every page in the wiki's `Pages/SUMMARY.md` is a command. There is no separate list to maintain: a new page on the
wiki is a new command in Discord.

## Commands

Everyone can use all of them.

| Command | What it does |
| --- | --- |
| `?mesh` | Links the page. As a reply to someone, the bot answers that person's message. |
| `?wiki` or `?guides` | Lists all pages and their commands |
| `/wiki <name>` | Links a page, with autocomplete on page titles |
| `/wikilist` | Lists all pages and their commands, visible only to you |
| `/wikireload` | Checks the wiki for changes right now. Once per 60 seconds for the whole bot. |
| A plain question | Only in the channels in `AUTO_REPLY_CHANNEL_IDS`, see below |

- An unknown `?word` is ignored, unless it is very close to a real command: "Did you mean `?meshes`?"
- Text after a command is fine: `?mesh this should help`.
- The bot never pings anyone, not even the person it replies to.
- Each user has a short cooldown. `?` commands during the cooldown are ignored.

## How pages become commands

| Kind | Example |
| --- | --- |
| The title | `Adding Skins` is `?adding-skins` |
| Singular and plural | `?mesh` and `?meshes` are the same |
| Parts of a title | `Displacement/Morphs` is also `?displacement` and `?morphs` |
| Key words | `Showcase Pose` is also `?pose`. Filler words are left out. |
| With the section in front | `?ak-meshes` for Batman: Arkham Knight. Works with all of the above. |

**Several matches.** If a word leads to several pages, the bot replies with the list and the exact command for each:
`?rain` gives `?meshes-rain` and `?knights-shading-rain`. A full title goes before a mere key word, so `?mesh` is the
page Meshes and not every page with "mesh" in its title.

**Hidden pages.** Pages that `.siteignore` excludes or hides get no command. Pages hidden with `hidden: true` at the
top of the page itself still do, because `SUMMARY.md` does not show that. Add a `hide:` line to `.siteignore` to leave
them out.

To see every command, the links, and all words with several matches:

```sh
docker compose run --rm modbot python -m modbot.listing
```

Changes go live within about 10 minutes: the bot checks every 5, and GitHub caches files for up to 5 more. That cache
also applies to `/wikireload`. The link itself works once the wiki's own build has finished.

If GitHub is down or `SUMMARY.md` is unusable, the bot keeps using the last good list, also after a restart.

## For wiki editors: extra commands (optional)

The bot needs no page for this. If you want extra commands, create `Pages/bot-commands.md`, in GitBook or on GitHub,
with this table. [`examples/bot-commands.md`](examples/bot-commands.md) is a working example.

| Page | Extra commands | Trigger phrases |
| --- | --- | --- |
| [Adding Skins](https://wiki.arkhammodding.dev/batman-arkham-knight/adding-skins) | suit, slot | add a character variant |

- **Page:** a link to the page. Its title also works if no other page has the same title.
- **Extra commands:** go before all automatic ones. Separate them with commas.
- **Trigger phrases:** help the bot recognise questions. Separate them with commas.
- A row with a mistake is skipped. `/wikireload` and the log say what is wrong with it.

A page made in GitBook is added to `SUMMARY.md`, so it would also appear on the website. To prevent that, add the line
`bot-commands.md` to `.siteignore`. The bot still reads it.

## Answering questions

In the channels in `AUTO_REPLY_CHANNEL_IDS`, and their threads and forum posts, the bot also answers questions such as
"How do I make a new suit slot?", with at most 3 pages.

This is word matching, not AI. The message must be phrased as a request for help, and must not be about things like
buying, unlocking or bosses. Its words are then compared with page titles and trigger phrases. The bot knows some
synonyms, such as suit for skin and model for mesh. If the question names another game than the page's section, the
page is left out.

Every question it considers is logged with its scores, but without the text of the message:

```
Question 1234 in channel 5678: answered with 1 (adding-skins 1.00, skin-showcase 0.50)
Question 1235 in channel 5678: below the threshold (capes 0.55)
```

If it answers too often, raise `AUTO_REPLY_MIN_SCORE`. If it misses questions, add trigger phrases, which is better
than lowering the score.

## Creating the Discord application

1. Open <https://discord.com/developers/applications> and create a **New Application**.
2. On the **Bot** page, use **Reset Token** and copy the token. It is shown only once. It goes into `.env` and
   nowhere else.
3. On the same page, under **Privileged Gateway Intents**, switch on **Message Content Intent**.
   Without it the bot cannot read `?mesh` or questions, and it refuses to start with a message saying so. The other two
   privileged intents stay off.
4. Invite the bot with this link. Replace `YOUR_APP_ID` with the Application ID from **General Information**:

   ```
   https://discord.com/oauth2/authorize?client_id=YOUR_APP_ID&scope=bot+applications.commands&permissions=84992
   ```

   `84992` is View Channel, Send Messages, Embed Links and Read Message History. If the bot should also answer in
   threads and forum posts, use `274877991936`, which adds Send Messages in Threads.

For the IDs in `.env`, turn on **Developer Mode** in Discord (Settings > Advanced), then right-click the server or
a channel and choose **Copy ID**.

## Settings

All settings are in `.env`. Start from `.env.example`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DISCORD_TOKEN` | required | The bot token |
| `GUILD_IDS` | required unless `SYNC_GLOBAL=true` | Servers that get the slash commands, comma-separated: `test_id,real_id` |
| `SYNC_GLOBAL` | `false` | `true` registers the slash commands in every server the bot is in, instead of only `GUILD_IDS` |
| `AUTO_REPLY_CHANNEL_IDS` | empty: nowhere | Channels where the bot answers questions, comma-separated. They can be in different servers. |
| `AUTO_REPLY_MIN_SCORE` | `0.65` | How sure it must be to answer, from 0.1 to 1 |
| `AUTO_REPLY_COOLDOWN_SECONDS` | `60` | At most one answer to a question per channel in this time |
| `GUIDES_REPO` | `TheDoctor15/Batman-Arkham-Modding-Wiki` | GitHub repository of the wiki. Must be public. |
| `GUIDES_BRANCH` | `main` | Branch |
| `WIKI_URL` | `https://wiki.arkhammodding.dev` | Address of the website |
| `OVERRIDES_PATH` | `Pages/bot-commands.md` | The optional page with extra commands |
| `REFRESH_MINUTES` | `5` | How often to check for changes, at least 1 |
| `COOLDOWN_SECONDS` | `3` | Per-user cooldown for commands, `0` turns it off |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |

`GUILD_IDS` only decides where slash commands appear. `?` commands work in every server the bot is in.

`compose.yml` sets `CACHE_DIR` to `/cache`, the volume with the last good page list.

After changing `.env`, run `docker compose up -d`. A plain `docker compose restart` does not read it again.

## Deploying

```sh
git clone https://github.com/YOUR_NAME/modbot.git ~/modbot
cd ~/modbot
cp .env.example .env
chmod 600 .env
nano .env
docker compose up -d --build
docker compose logs -f
```

The log should show `Slash commands synced`, `Loaded … pages from GitHub` and `Connected as …`. Ctrl+C leaves
the log, the bot keeps running. After about a minute, `docker compose ps` should say `healthy`.

### Updating

```sh
cd ~/modbot
./update.sh
```

It shows the incoming commits and the full diff, and asks before it applies them and rebuilds. Nothing is deployed
automatically. It applies exactly the commit it showed you, even if something newer was pushed in the meantime.

### Health and self-healing

While connected to Discord, the bot touches `/tmp/heartbeat` every minute. The container turns `unhealthy` when that
file is older than about 3 minutes. Docker only reports this and does not restart the container.

So the bot restarts itself: a watchdog thread ends the process with exit code 70, and `restart: unless-stopped` starts
it again. This happens when

- there was no heartbeat for 10 minutes: the bot hangs, or cannot reach Discord, or
- the refresh loop did not run for 3 intervals plus 5 minutes, which is 20 minutes by default.

GitHub being down is not a reason to restart. The log then says `No sign of life from the … loop`.

### Container

No ports, no host mounts, no Docker socket, its own network, a non-root user, a read-only file system, no
capabilities, and limits on memory, CPU and processes. The only writable places are the `cache` volume and a small
in-memory `/tmp`.

### Troubleshooting

| Log message | Fix |
| --- | --- |
| `Discord rejected the token` | Reset the token in the developer portal and update `.env` |
| `The Message Content intent is off` | See step 3 of creating the application |
| `Could not sync slash commands` | Check that ID in `GUILD_IDS`, and invite the bot to that server again with the link above. Other servers are not affected. |
| `Could not fetch Pages/SUMMARY.md` | GitHub is unreachable. The bot keeps the last good list and tries again. |
| `Pages/SUMMARY.md does not exist` | Check `GUIDES_REPO` and `GUIDES_BRANCH` |
| `No sign of life from the … loop` | The bot restarted itself. If it keeps happening, check the network. |
| `Missing permissions to answer in channel` | Give the bot the four permissions in that channel |

## Development

Run the tests on the same base image as production:

```sh
docker build --target test -t modbot:test .
docker run --rm modbot:test
```

| File | Contents |
| --- | --- |
| `modbot/wiki.py` | `SUMMARY.md` and `.siteignore` to pages, links and commands |
| `modbot/overrides.py` | The optional table with extra commands |
| `modbot/questions.py` | Matching plain-language questions, synonyms |
| `modbot/store.py` | Fetching from GitHub and the cache on disk |
| `modbot/bot.py` | Everything Discord |
| `modbot/watchdog.py` | Ends the process when a loop stalls |
| `modbot/listing.py` | Prints all commands |
| `tests/fixtures/` | The wiki's real `SUMMARY.md` and `.siteignore` of 2026-12-06 |

Links follow the rules in the wiki's `Builder/build.py`. That builder can also take other URLs from a
`slug-map.json` or `sitemap-pages.xml` in `Pages/`. The wiki has neither, and the bot does not support them.
