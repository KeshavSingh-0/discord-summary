"""The Discord client: runs on a schedule and DMs the owner."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import anthropic
import discord
from discord import app_commands
from discord.ext import tasks

from .collect import can_read, collect
from .config import Config
from .render import render
from .state import State
from .summarize import Declined, Summarizer, Unavailable

log = logging.getLogger(__name__)


class DigestBot(discord.Client):
    def __init__(self, config: Config, summarizer: Summarizer | None = None):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.message_content = True  # privileged: enable it in the Developer Portal
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.state = State(config.state_path)
        self.summarizer = summarizer or Summarizer(
            anthropic.AsyncAnthropic(), config.model, config.about, str(config.timezone)
        )
        self.lock = asyncio.Lock()
        self.background: set[asyncio.Task] = set()
        self.tree = app_commands.CommandTree(self)
        self._add_commands()

    async def setup_hook(self) -> None:
        await self.tree.sync()
        self.tick.start()

    async def on_ready(self) -> None:
        log.info("Logged in as %s, in %d servers", self.user, len(self.guilds))

    # --- schedule ---

    @tasks.loop(minutes=1)
    async def tick(self) -> None:
        # Compared with the saved time, so a restart neither skips nor repeats a digest.
        last = self.state.last_run
        due = last is None or datetime.now(timezone.utc) >= last + timedelta(hours=self.config.interval_hours)
        if due and not self.lock.locked():
            await self.safe_run()

    @tick.before_loop
    async def before_tick(self) -> None:
        await self.wait_until_ready()

    async def safe_run(self) -> None:
        try:
            await self.run_digest()
        except Exception:
            log.exception("Digest run failed; unread messages are kept for the next one")

    # --- digest ---

    async def run_digest(self) -> None:
        async with self.lock:
            until = datetime.now(timezone.utc)
            # Saved first, so a run that keeps failing waits its turn instead of looping.
            self.state.finish_run(until)
            user = await self.fetch_user(self.config.owner_id)
            quiet, notes = [], []
            for guild in list(self.guilds):
                if guild.unavailable or self.config.server(guild).ignore:
                    continue
                try:
                    note = await self.digest_guild(guild, user, until)
                except discord.Forbidden as error:
                    if error.code == 50007:  # the owner's DMs are closed: no point going on
                        raise
                    log.exception("No access while reading %s", guild.name)
                    note = f"⚠️ {guild.name}: Discord denied access. I'll retry next time."
                except Exception:
                    log.exception("Digest for %s failed", guild.name)
                    note = f"⚠️ {guild.name}: something went wrong. I'll retry next time."
                if note == "quiet":
                    quiet.append(guild.name)
                elif note:
                    notes.append(note)
            if quiet:
                notes.append(f"Nothing for you in: {', '.join(quiet)}")
            if notes:
                await self.send_text(user, "\n".join(notes))

    async def digest_guild(self, guild, user, until: datetime) -> str | None:
        """Send one server's digest. Returns "quiet", a note for the owner, or None."""
        try:
            owner = await guild.fetch_member(user.id)
        except discord.NotFound:
            return None  # someone else's server: never read it
        self.state.start_guild(guild.id, until - timedelta(hours=self.config.interval_hours))
        collected = await collect(guild, owner, self.state, until, self.config)

        note = None
        embeds = []
        if collected.items:
            try:
                embeds = render(await self.summarizer.summarize(collected), collected)
            except Unavailable as error:
                return f"⚠️ {guild.name}: no digest because {error}. I'll retry next time."
            except Declined:
                note = f"⚠️ {guild.name}: Claude declined to summarize this batch, so it was skipped."
        for embed in embeds:
            await user.send(embed=embed)
        # Only after delivery, so a failure means a retry instead of a gap.
        self.state.advance(guild.id, until, collected.behind)
        return note or (None if embeds else "quiet")

    async def send_text(self, user, text: str) -> None:
        for start in range(0, len(text), 1900):
            await user.send(text[start : start + 1900])

    # --- commands, only shown in the bot's DMs ---

    def _add_commands(self) -> None:
        @self.tree.command(name="digest", description="Send a digest of everything since the last one")
        @app_commands.allowed_contexts(guilds=False, dms=True, private_channels=False)
        async def digest(interaction: discord.Interaction):
            if not await self.is_owner(interaction):
                return
            if self.lock.locked():
                await interaction.response.send_message("Already working on one.")
                return
            await interaction.response.send_message("On it. This can take a few minutes.")
            task = asyncio.create_task(self.safe_run())
            self.background.add(task)
            task.add_done_callback(self.background.discard)

        @self.tree.command(name="status", description="Show which servers and channels are covered")
        @app_commands.allowed_contexts(guilds=False, dms=True, private_channels=False)
        async def status(interaction: discord.Interaction):
            if not await self.is_owner(interaction):
                return
            await interaction.response.defer()
            text = await self.status_text()
            await interaction.followup.send(text[:1990])

    async def is_owner(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.config.owner_id:
            return True
        await interaction.response.send_message("This is a private bot.", ephemeral=True)
        return False

    async def status_text(self) -> str:
        lines = []
        for guild in self.guilds:
            if self.config.server(guild).ignore:
                lines.append(f"**{guild.name}**: ignored in profile.toml")
                continue
            try:
                owner = await guild.fetch_member(self.config.owner_id)
            except discord.NotFound:
                lines.append(f"**{guild.name}**: skipped, you're not a member")
                continue
            visible = [c for c in guild.text_channels if can_read(c, owner)]
            blocked = [c.name for c in visible if not can_read(c, guild.me)]
            line = f"**{guild.name}**: reading {len(visible) - len(blocked)} of your {len(visible)} text channels"
            if blocked:
                line += f" (no access to {', '.join('#' + b for b in blocked)})"
            lines.append(line)
        if last := self.state.last_run:
            upcoming = last + timedelta(hours=self.config.interval_hours)
            lines.append(f"Next digest {discord.utils.format_dt(upcoming, 'R')}")
        return "\n".join(lines) or "I'm not in any servers yet."
