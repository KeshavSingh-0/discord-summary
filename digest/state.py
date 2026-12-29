"""Remembers how far each server has been read, so nothing is repeated or missed.

Only timestamps and IDs are stored, never message content.
"""

import json
import os
from datetime import datetime
from pathlib import Path


class State:
    def __init__(self, path: Path):
        self.path = path
        self.data = {"last_run": None, "guilds": {}}
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))

    @property
    def last_run(self) -> datetime | None:
        raw = self.data["last_run"]
        return datetime.fromisoformat(raw) if raw else None

    def finish_run(self, when: datetime) -> None:
        self.data["last_run"] = when.isoformat()
        self._save()

    def start_guild(self, guild_id: int, default_since: datetime) -> None:
        """Give a newly seen server a starting point that survives failed runs."""
        if str(guild_id) not in self.data["guilds"]:
            self.advance(guild_id, default_since, {})

    def since(self, guild_id: int, channel_id: int) -> datetime:
        guild = self.data["guilds"][str(guild_id)]
        return datetime.fromisoformat(guild["behind"].get(str(channel_id), guild["since"]))

    def oldest(self, guild_id: int) -> datetime:
        guild = self.data["guilds"][str(guild_id)]
        return min(datetime.fromisoformat(t) for t in (guild["since"], *guild["behind"].values()))

    def advance(self, guild_id: int, until: datetime, behind: dict[int, datetime]) -> None:
        """Mark a server read up to `until`, except channels that failed to load."""
        self.data["guilds"][str(guild_id)] = {
            "since": until.isoformat(),
            "behind": {str(c): t.isoformat() for c, t in behind.items()},
        }
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
