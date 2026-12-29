"""Settings from the environment (.env) and the optional profile.toml."""

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class ServerProfile:
    notes: str = ""
    ignore: bool = False
    ignore_channels: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Config:
    discord_token: str
    owner_id: int
    interval_hours: float = 3
    timezone: ZoneInfo = ZoneInfo("UTC")
    model: str = "claude-opus-5-6"
    max_messages: int = 1000
    state_path: Path = Path("data/state.json")
    about: str = ""
    servers: dict[str, ServerProfile] = field(default_factory=dict)

    def server(self, guild) -> ServerProfile:
        return self.servers.get(str(guild.id)) or self.servers.get(guild.name) or ServerProfile()


def load_profile(path: Path) -> tuple[str, dict[str, ServerProfile]]:
    if not path.exists():
        return "", {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    servers = {
        name: ServerProfile(
            notes=s.get("notes", ""),
            ignore=s.get("ignore", False),
            ignore_channels=frozenset(str(c).lstrip("#") for c in s.get("ignore_channels", [])),
        )
        for name, s in data.get("servers", {}).items()
    }
    return data.get("about", ""), servers


def load_config() -> Config:
    missing = [k for k in ("DISCORD_TOKEN", "OWNER_ID") if not os.environ.get(k)]
    if missing:
        raise SystemExit(f"Missing {', '.join(missing)}. Copy .env.example to .env and fill it in.")
    interval = float(os.environ.get("INTERVAL_HOURS") or 3)
    if interval <= 0:
        raise SystemExit("INTERVAL_HOURS must be greater than 0.")
    about, servers = load_profile(Path("profile.toml"))
    return Config(
        discord_token=os.environ["DISCORD_TOKEN"],
        owner_id=int(os.environ["OWNER_ID"]),
        interval_hours=interval,
        timezone=ZoneInfo(os.environ.get("TIMEZONE") or "UTC"),
        model=os.environ.get("MODEL") or "claude-opus-5-6",
        max_messages=int(os.environ.get("MAX_MESSAGES_PER_CHANNEL") or 1000),
        about=about,
        servers=servers,
    )
