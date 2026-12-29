"""Reads new messages from one server, limited to what the owner can see there."""

import logging
from dataclasses import dataclass, field
from datetime import datetime

import discord

from .config import ServerProfile
from .state import State

log = logging.getLogger(__name__)


@dataclass
class Item:
    channel: str
    text: str
    url: str


@dataclass
class Collected:
    server: str
    identity: str
    items: list[Item] = field(default_factory=list)
    channels: int = 0
    unreadable: list[str] = field(default_factory=list)  # owner can see it, the bot can't
    truncated: list[str] = field(default_factory=list)  # over the per-channel limit
    behind: dict[int, datetime] = field(default_factory=dict)  # failed, retried next run


def can_read(channel, member: discord.Member) -> bool:
    try:
        perms = channel.permissions_for(member)
    except discord.ClientException:  # thread whose parent channel isn't visible
        return False
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)) and not perms.connect:
        return False  # their text chat needs the connect permission too
    return perms.view_channel and perms.read_message_history


async def owner_in_thread(thread: discord.Thread, owner: discord.Member) -> bool:
    """Private threads are only visible to their members and to thread moderators."""
    if not thread.is_private() or thread.permissions_for(owner).manage_threads:
        return True
    try:
        await thread.fetch_member(owner.id)
        return True
    except discord.HTTPException:
        return False


def describe_owner(guild: discord.Guild, owner: discord.Member, profile: ServerProfile) -> str:
    roles = [r.name for r in reversed(owner.roles) if not r.is_default()]
    perms = owner.guild_permissions
    powers = [
        label
        for flag, label in (
            ("administrator", "administrator"),
            ("manage_guild", "manage server"),
            ("manage_channels", "manage channels"),
            ("manage_roles", "manage roles"),
            ("kick_members", "kick members"),
            ("ban_members", "ban members"),
            ("moderate_members", "time out members"),
            ("manage_messages", "manage messages"),
            ("manage_events", "manage events"),
        )
        if getattr(perms, flag)
    ]
    lines = [
        f"Display name: {owner.display_name} (username {owner.name})",
        f"Roles, highest first: {', '.join(roles) or 'none'}",
        f"Staff permissions: {', '.join(powers) or 'none'}",
    ]
    if guild.owner_id == owner.id:
        lines.append("Owns this server.")
    if profile.notes:
        lines.append(f"In their own words: {profile.notes}")
    return "\n".join(lines)


def body(message: discord.Message) -> str:
    parts = [message.clean_content]
    for snapshot in message.message_snapshots:
        parts.append(f"[forwarded] {snapshot.content}")
    for embed in message.embeds:
        fields = [f"{f.name}: {f.value}" for f in embed.fields]
        text = " | ".join(t for t in (embed.title, embed.description, *fields) if t)
        if text:
            parts.append(f"[embed] {text}")
    if message.poll:
        answers = ", ".join(a.text for a in message.poll.answers)
        parts.append(f"[poll] {message.poll.question} ({answers})")
    if message.attachments:
        parts.append(f"[files] {', '.join(a.filename for a in message.attachments)}")
    return "\n".join(p for p in parts if p)


def tags(message: discord.Message, owner: discord.Member) -> list[str]:
    """How a message involves the owner, worked out here rather than by the model."""
    found = []
    if message.author.id == owner.id:
        found.append("FROM YOU")
    replied = message.reference.resolved if message.reference else None
    if isinstance(replied, discord.Message) and replied.author.id == owner.id:
        found.append("REPLY TO YOU")
    if any(u.id == owner.id for u in message.mentions):
        found.append("MENTIONS YOU")
    owned = {r.id for r in owner.roles}
    found += [f"PINGS YOUR ROLE {r.name}" for r in message.role_mentions if r.id in owned]
    if message.mention_everyone:
        found.append("PINGS EVERYONE")
    return found


def format_message(message: discord.Message, owner: discord.Member, tz) -> str:
    # No brackets in names and indented extra lines, so members can't fake a tag or a message.
    name = message.author.display_name.translate({ord("["): "(", ord("]"): ")"})
    head = f"{message.created_at.astimezone(tz):%a %d %b %H:%M} {name}"
    head += "".join(f" [{t}]" for t in tags(message, owner))
    replied = message.reference.resolved if message.reference else None
    if isinstance(replied, discord.Message):
        quote = " ".join(replied.clean_content.split())
        quote = quote[:200] + ("…" if len(quote) > 200 else "")
        head += f' (replying to {replied.author.display_name}: "{quote}")'
    return f"{head}: {body(message)}".replace("\n", "\n    ")


async def find_channels(guild, owner, since: datetime, profile: ServerProfile, out: Collected):
    """Every place in the server the owner can read, including threads and forum posts."""

    def ignored(channel) -> bool:
        parent = getattr(channel, "parent", None)
        names = {channel.name, str(channel.id)}
        if parent:
            names |= {parent.name, str(parent.id)}
        return bool(names & profile.ignore_channels)

    parents = [*guild.text_channels, *guild.forums]
    threads = {t.id: t for t in await guild.active_threads()}
    for parent in parents:
        if ignored(parent) or not can_read(parent, owner) or not can_read(parent, guild.me):
            continue
        # Threads can auto-archive after an hour, so a busy one may already be closed.
        try:
            async for thread in parent.archived_threads(limit=None):
                if thread.archive_timestamp <= since:
                    break
                threads[thread.id] = thread
        except discord.HTTPException as error:
            log.warning("Archived threads of #%s in %s: %s", parent.name, guild.name, error)

    for channel in [*guild.text_channels, *guild.voice_channels, *guild.stage_channels, *threads.values()]:
        if ignored(channel) or not can_read(channel, owner):
            continue
        if isinstance(channel, discord.Thread) and not await owner_in_thread(channel, owner):
            continue
        if not can_read(channel, guild.me):
            out.unreadable.append(channel.name)
            continue
        yield channel


async def collect(guild, owner, state: State, until: datetime, config) -> Collected:
    profile = config.server(guild)
    out = Collected(guild.name, describe_owner(guild, owner, profile))
    guild_since = state.oldest(guild.id)

    async for channel in find_channels(guild, owner, guild_since, profile, out):
        since = state.since(guild.id, channel.id)
        parent = getattr(channel, "parent", None)
        name = f"#{parent.name} > {channel.name}" if parent else f"#{channel.name}"
        try:
            # Newest first, so that going over the limit drops the oldest messages.
            messages = [
                m
                async for m in channel.history(
                    after=since, before=until, limit=config.max_messages + 1, oldest_first=False
                )
            ]
        except discord.Forbidden:
            out.unreadable.append(channel.name)
            continue
        except discord.HTTPException as error:
            log.warning("Couldn't read %s in %s: %s", name, guild.name, error)
            out.behind[channel.id] = since
            continue

        if len(messages) > config.max_messages:
            messages.pop()
            out.truncated.append(name)
        items = [
            Item(name, format_message(m, owner, config.timezone), m.jump_url)
            for m in reversed(messages)
            if m.author.id != guild.me.id and not m.is_system() and body(m)
        ]
        if items:
            out.channels += 1
            out.items += items
    return out
