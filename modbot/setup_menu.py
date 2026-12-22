# /setup: a menu only the person who ran it sees. Changes are a draft until Save.

import re
from collections.abc import Callable
from dataclasses import fields, replace

import discord
from discord import ui

from .settings import FEATURES, MAX_CHANNELS, GuildSettings, SettingsStore

PICKINESS = [("Relaxed", 0.5), ("Normal", 0.65), ("Strict", 0.8), ("Very strict", 0.9)]
ANSWER_COOLDOWNS = [0, 10, 30, 60, 300, 900]
USER_COOLDOWNS = [0, 3, 5, 10, 30]
CUSTOM = "custom"
TIMEOUT = 14 * 60  # the interaction token dies at 15 and we need it to close the menu
COLOUR = 0xFF7B19

# what the bot needs in an auto-answer channel. forum posts are threads
NEEDED = {"view_channel": "View Channel", "send_messages": "Send Messages", "embed_links": "Embed Links",
          "read_message_history": "Read Message History"}
NEEDED_FORUM = {**{k: v for k, v in NEEDED.items() if k != "send_messages"},
                "send_messages_in_threads": "Send Messages in Threads"}

Problems = Callable[[int], list[str]]  # channel id -> missing permissions
Explain = Callable[[str, GuildSettings], str]  # question -> what the bot would do


def channel_problems(guild: discord.Guild | None, channel_id: int) -> list[str]:
    channel = guild.get_channel(channel_id) if guild else None
    if channel is None:
        return ["the channel is gone"]
    needed = NEEDED_FORUM if isinstance(channel, discord.ForumChannel) else NEEDED
    perms = channel.permissions_for(guild.me)
    return [label for name, label in needed.items() if not getattr(perms, name)]


def seconds(value: float) -> str:
    if not value:
        return "off"
    return f"{value / 60:g} min" if value >= 60 and value % 60 == 0 else f"{value:g} s"


def pickiness(value: float) -> str:
    name = next((n for n, v in PICKINESS if v == value), "Custom")
    return f"{name} ({value:g})"


def parse_seconds(text: str) -> float:
    # "30", "30s", "5m", "2 min"
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(s|sec|secs|seconds?|m|min|mins|minutes?)?\s*", text.lower())
    if not found:
        raise ValueError("Type a number of seconds, like 30 or 5m.")
    value = float(found[1]) * (60 if found[2] and found[2].startswith("m") else 1)
    if not 0 <= value <= 86400:
        raise ValueError("That's more than a day.")
    return value


def parse_score(text: str) -> float:
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError:
        raise ValueError("Type a number between 0.1 and 1, like 0.7.") from None
    if not 0.1 <= value <= 1:
        raise ValueError("It has to be between 0.1 and 1.")
    return round(value, 2)


class SetupDraft:
    def __init__(self, store: SettingsStore, guild_id: int):
        self.store = store
        self.guild_id = guild_id
        self.saved = self.draft = store.get(guild_id)

    @property
    def dirty(self) -> bool:
        return self.draft != self.saved

    def set(self, **values) -> None:
        self.draft = replace(self.draft, **values)

    def unsaved(self, name: str) -> bool:
        return getattr(self.draft, name) != getattr(self.saved, name)

    @property
    def first_time(self) -> bool:
        return self.store.last_change(self.guild_id) is None and not self.store.changed(self.guild_id)

    def save(self, user_id: int, mark: bool = False) -> dict:
        # only what this menu changed, so two people editing at once don't undo each other.
        # mark: record it even with no changes, so the walkthrough doesn't come back
        changes = {f.name: getattr(self.draft, f.name) for f in fields(GuildSettings) if self.unsaved(f.name)}
        if changes or mark:
            self.store.update(self.guild_id, by=user_id, **changes)
        self.saved = self.draft = self.store.get(self.guild_id)
        return changes

    def discard(self) -> None:
        self.saved = self.draft = self.store.get(self.guild_id)

    def reset(self, user_id: int) -> None:
        self.store.reset(self.guild_id, by=user_id)
        self.saved = self.draft = self.store.get(self.guild_id)

    def embed(self, problems: Problems) -> discord.Embed:
        changed = self.store.changed(self.guild_id)
        d = self.draft

        def mark(*names: str) -> str:
            if any(self.unsaved(n) for n in names):
                return " ✏️"
            return "" if any(n in changed for n in names) else " *(default)*"

        channels = ", ".join(f"<#{c}>" for c in sorted(d.channels)) or "none yet, pick some below"
        lines = [f"**Auto-answer channels**{mark('channels')}", channels]
        for channel in sorted(d.channels):
            if missing := problems(channel):
                lines.append(f"⚠️ <#{channel}>: missing {', '.join(missing)}")
        features = " · ".join(f"{label} {'✅' if getattr(d, key) else '❌'}" for key, label in FEATURES.items())
        lines += [
            "",
            f"**Features**{mark(*FEATURES)}",
            features,
            "",
            f"**Pickiness:** {pickiness(d.min_score)}{mark('min_score')}",
            f"**Auto-answer cooldown:** {seconds(d.answer_cooldown)} per channel{mark('answer_cooldown')}",
            f"**Command cooldown:** {seconds(d.user_cooldown)} per person{mark('user_cooldown')}",
        ]
        if self.dirty:
            lines += ["", "✏️ **Unsaved changes.** Press Save to keep them."]
        if last := self.store.last_change(self.guild_id):
            lines += ["", f"*Last changed by <@{last[0]}> <t:{last[1]}:R>*"]
        return discord.Embed(title="Bot settings", description="\n".join(lines), colour=COLOUR)


class SetupView(ui.View):
    def __init__(self, draft: SetupDraft, owner_id: int, problems: Problems, explain: Explain,
                 opened: discord.Interaction | None = None, log=None):
        super().__init__(timeout=TIMEOUT)
        self.draft = draft
        self.owner_id = owner_id
        self.problems = problems
        self.explain = explain
        self.opened = opened  # the /setup interaction, to close the menu on timeout
        self.log = log
        self.page = "step1" if draft.first_time else "main"  # walkthrough on a server's first /setup
        self.build()

    def embed(self) -> discord.Embed:
        if self.page.startswith("step"):
            return self.step_embed()
        return self.draft.embed(self.problems)

    def step_embed(self) -> discord.Embed:
        d = self.draft.draft
        step = int(self.page[-1])
        if step == 1:
            channels = ", ".join(f"<#{c}>" for c in sorted(d.channels)) or "none"
            lines = ["**Where should I answer questions?**",
                     "Pick the channels where I reply to questions by myself, like a help channel. "
                     "Pick several, or none if you only want the commands.", "", f"**Picked:** {channels}"]
            lines += [f"⚠️ <#{c}>: missing {', '.join(m)}" for c in sorted(d.channels) if (m := self.problems(c))]
        elif step == 2:
            lines = ["**What should be on?**",
                     "- **?commands**: links pages, like `?mesh`",
                     "- **auto-answers**: replies to questions in the channels from step 1",
                     "- **/dlc**: looks up DLC folder numbers", "",
                     "**On:** " + (", ".join(label for key, label in FEATURES.items() if getattr(d, key)) or "nothing")]
        else:
            channels = ", ".join(f"<#{c}>" for c in sorted(d.channels)) or "none"
            features = ", ".join(label for key, label in FEATURES.items() if getattr(d, key)) or "nothing"
            lines = ["**Try it out**",
                     "Press **Test a question** and type something a member might ask. "
                     "I'll show what I'd answer. Nothing gets posted.", "",
                     f"**Channels:** {channels}", f"**On:** {features}", "",
                     "Press **Finish** to save. Pickiness and cooldowns are under /setup later."]
        return discord.Embed(title=f"Set up the bot · {step}/3", description="\n".join(lines), colour=COLOUR)

    async def refresh(self, interaction: discord.Interaction, note: str | None = None) -> None:
        self.build()
        await interaction.response.edit_message(content=note, embed=self.embed(), view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("This menu belongs to someone else, run /setup.", ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        if self.opened is None:
            return
        note = "Menu closed. Unsaved changes were thrown away." if self.draft.dirty else "Menu closed."
        try:
            await self.opened.edit_original_response(content=f"{note} Run /setup to open it again.", view=None)
        except discord.HTTPException:
            pass

    # layout

    def build(self) -> None:
        self.clear_items()
        if self.page == "step1":
            self._channels(row=0)
            self._button("Next ›", discord.ButtonStyle.primary, self.on_next, 1)
            self._button("Skip, show all settings", discord.ButtonStyle.secondary, self.on_skip, 1)
            return
        if self.page == "step2":
            self._features(row=0)
            self._button("‹ Back", discord.ButtonStyle.secondary, self.on_back, 1)
            self._button("Next ›", discord.ButtonStyle.primary, self.on_next, 1)
            self._button("Skip, show all settings", discord.ButtonStyle.secondary, self.on_skip, 1)
            return
        if self.page == "step3":
            self._button("Test a question", discord.ButtonStyle.secondary, self.on_test, 0)
            self._button("‹ Back", discord.ButtonStyle.secondary, self.on_back, 0)
            self._button("Finish", discord.ButtonStyle.success, self.on_finish, 0)
            return
        if self.page == "confirm":
            self._button("Yes, reset everything", discord.ButtonStyle.danger, self.on_reset_yes, 0)
            self._button("No", discord.ButtonStyle.secondary, self.on_reset_no, 0)
            return
        if self.page == "main":
            self._channels()
            self._features()
            row = 2
        else:
            d = self.draft.draft
            self._limit("min_score", "Pickiness", [(f"{n} ({v:g})", v) for n, v in PICKINESS], d.min_score,
                        pickiness, 0)
            self._limit("answer_cooldown", "Auto-answer cooldown",
                        [(f"{seconds(v)} per channel", v) for v in ANSWER_COOLDOWNS], d.answer_cooldown,
                        lambda v: f"{seconds(v)} per channel", 1)
            self._limit("user_cooldown", "Command cooldown",
                        [(f"{seconds(v)} per person", v) for v in USER_COOLDOWNS], d.user_cooldown,
                        lambda v: f"{seconds(v)} per person", 2)
            row = 3
        self._button("Save", discord.ButtonStyle.success, self.on_save, row, disabled=not self.draft.dirty)
        self._button("Discard", discord.ButtonStyle.secondary, self.on_discard, row, disabled=not self.draft.dirty)
        if self.page == "main":
            self._button("Limits ›", discord.ButtonStyle.primary, self.on_page, row)
        else:
            self._button("‹ Channels & features", discord.ButtonStyle.primary, self.on_page, row)
        self._button("Test a question", discord.ButtonStyle.secondary, self.on_test, row)
        self._button("Reset…", discord.ButtonStyle.danger, self.on_reset, row)

    def _button(self, label, style, callback, row, disabled=False) -> None:
        button = ui.Button(label=label, style=style, row=row, disabled=disabled)
        button.callback = callback
        self.add_item(button)

    def _channels(self, row: int = 0) -> None:
        picked = sorted(self.draft.draft.channels)
        select = ui.ChannelSelect(
            placeholder="Auto-answer channels (pick any)", row=row, min_values=0, max_values=MAX_CHANNELS,
            channel_types=[discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.forum],
            default_values=[discord.SelectDefaultValue.from_channel(discord.Object(c)) for c in picked])

        async def callback(interaction: discord.Interaction) -> None:
            self.draft.set(channels=frozenset(c.id for c in select.values))
            await self.refresh(interaction)

        select.callback = callback
        self.add_item(select)

    def _features(self, row: int = 1) -> None:
        d = self.draft.draft
        select = ui.Select(placeholder="Features that are on", row=row, min_values=0, max_values=len(FEATURES),
                           options=[discord.SelectOption(label=label, value=key, default=getattr(d, key))
                                    for key, label in FEATURES.items()])

        async def callback(interaction: discord.Interaction) -> None:
            self.draft.set(**{key: key in select.values for key in FEATURES})
            await self.refresh(interaction)

        select.callback = callback
        self.add_item(select)

    def _limit(self, name, title, presets, current, describe, row) -> None:
        if current not in [v for _, v in presets]:
            presets = [*presets, (f"Custom: {describe(current)}", current)]
        options = [discord.SelectOption(label=label[:100], value=str(v), default=v == current) for label, v in presets]
        options.append(discord.SelectOption(label="Custom…", value=CUSTOM, description="Type your own value"))
        select = ui.Select(placeholder=title, row=row, options=options)

        async def callback(interaction: discord.Interaction) -> None:
            if select.values[0] == CUSTOM:
                await interaction.response.send_modal(NumberModal(self, name, title, current))
                return
            self.draft.set(**{name: float(select.values[0])})
            await self.refresh(interaction)

        select.callback = callback
        self.add_item(select)

    # buttons

    async def on_next(self, interaction: discord.Interaction) -> None:
        self.page = f"step{int(self.page[-1]) + 1}"
        await self.refresh(interaction)

    async def on_back(self, interaction: discord.Interaction) -> None:
        self.page = f"step{int(self.page[-1]) - 1}"
        await self.refresh(interaction)

    async def on_skip(self, interaction: discord.Interaction) -> None:
        self.page = "main"
        await self.refresh(interaction, "Here's everything. Nothing is saved until you press Save.")

    async def on_finish(self, interaction: discord.Interaction) -> None:
        changes = self.draft.save(interaction.user.id, mark=True)
        if self.log:
            self.log.info("Guild %s set up by user %s: %s", self.draft.guild_id, interaction.user.id,
                          ", ".join(f"{k}={sorted(v) if isinstance(v, frozenset) else v}" for k, v in changes.items())
                          or "defaults")
        self.page = "main"
        await self.refresh(interaction, "All set! This is the full menu, open it any time with /setup.")

    async def on_save(self, interaction: discord.Interaction) -> None:
        changes = self.draft.save(interaction.user.id)
        if self.log and changes:
            self.log.info("Settings for guild %s changed by user %s: %s", self.draft.guild_id, interaction.user.id,
                          ", ".join(f"{k}={sorted(v) if isinstance(v, frozenset) else v}" for k, v in changes.items()))
        await self.refresh(interaction, "Saved.")

    async def on_discard(self, interaction: discord.Interaction) -> None:
        self.draft.discard()
        await self.refresh(interaction, "Changes thrown away.")

    async def on_page(self, interaction: discord.Interaction) -> None:
        self.page = "limits" if self.page == "main" else "main"
        await self.refresh(interaction)

    async def on_test(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(TestModal(self))

    async def on_reset(self, interaction: discord.Interaction) -> None:
        self.page = "confirm"
        await self.refresh(interaction, "**Reset everything to the defaults?** This saves straight away.")

    async def on_reset_yes(self, interaction: discord.Interaction) -> None:
        self.draft.reset(interaction.user.id)
        if self.log:
            self.log.info("Settings for guild %s reset by user %s", self.draft.guild_id, interaction.user.id)
        self.page = "main"
        await self.refresh(interaction, "Back to the defaults.")

    async def on_reset_no(self, interaction: discord.Interaction) -> None:
        self.page = "main"
        await self.refresh(interaction)


class NumberModal(ui.Modal):
    def __init__(self, view: SetupView, name: str, title: str, current: float):
        super().__init__(title=title[:45])
        self.view, self.name = view, name
        score = name == "min_score"
        self.field = ui.TextInput(default=f"{current:g}", max_length=10,
                                  placeholder="0.1 to 1, like 0.7" if score else "seconds, like 30 or 5m")
        self.add_item(ui.Label(text="Pickiness" if score else "Cooldown",
                               description="Higher = only answer when it's sure" if score else "0 turns it off",
                               component=self.field))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            value = (parse_score if self.name == "min_score" else parse_seconds)(self.field.value)
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        self.view.draft.set(**{self.name: value})
        await self.view.refresh(interaction)


class TestModal(ui.Modal, title="Test a question"):
    def __init__(self, view: SetupView):
        super().__init__()
        self.view = view
        self.question = ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000,
                                     placeholder="how do I make a new suit slot?")
        self.add_item(ui.Label(text="Question", description="Nothing gets posted, uses the settings in the menu",
                               component=self.question))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = self.view.explain(self.question.value, self.view.draft.draft)
        await interaction.response.send_message(text, ephemeral=True)
