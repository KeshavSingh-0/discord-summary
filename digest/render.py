"""Formats a digest as Discord embeds."""

import discord

from .collect import Collected
from .summarize import Digest, Entry

LIMIT = 4000  # Discord allows 4096 characters in an embed description


def _links(entry: Entry, collected: Collected) -> str:
    """Link the cited messages, dropping any ID that isn't in the transcript."""
    urls = []
    for source in entry.sources[:3]:
        number = source.strip().lstrip("m")
        if number.isdecimal() and int(number) < len(collected.items):
            urls.append(collected.items[int(number)].url)
    return "".join(f" [↗]({u})" for u in dict.fromkeys(urls))


def _line(entry: Entry, collected: Collected, due: str = "") -> str:
    # Break up masked links, so text from a server can't disguise where a link goes.
    text = " ".join(entry.text.split()).replace("](", "] (")[:1500]
    due = f" **(due: {due[:100]})**" if due else ""
    return f"• {text}{due}{_links(entry, collected)}"


def render(digest: Digest, collected: Collected) -> list[discord.Embed]:
    lines = []
    if digest.action_items:
        lines += ["**✅ Action items**", *(_line(a, collected, a.due) for a in digest.action_items), ""]
    if digest.involving_you:
        lines += ["**💬 Involving you**", *(_line(e, collected) for e in digest.involving_you), ""]
    if digest.new_information:
        lines += ["**📰 What's new**", *(_line(e, collected) for e in digest.new_information), ""]

    pages, page = [], ""
    for line in lines:
        if len(page) + len(line) + 1 > LIMIT:
            pages.append(page)
            page = ""
        page += line + "\n"
    if page.strip():
        pages.append(page)

    embeds = [discord.Embed(description=p.strip(), color=discord.Color.blurple()) for p in pages]
    if embeds:
        embeds[0].title = collected.server[:256]
        embeds[-1].set_footer(text=footer(collected))
    return embeds


def footer(collected: Collected) -> str:
    text = f"{len(collected.items)} new messages in {collected.channels} channels"
    if collected.truncated:
        text += f" · only the newest read in {', '.join(collected.truncated)}"
    if collected.behind:
        text += f" · {len(collected.behind)} channels failed to load, will retry"
    return text[:2000]
