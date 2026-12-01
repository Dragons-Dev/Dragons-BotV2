from dataclasses import dataclass
from datetime import datetime

import discord
from discord import ApplicationCommandError


class CommandDisabledError(ApplicationCommandError):
    pass


class InsufficientPermission(ApplicationCommandError):
    pass


@dataclass(kw_only=True)
class Event:
    id: str
    host: int
    name: str
    time: datetime
    invites: list[discord.User]
    mode: str


@dataclass(kw_only=True)
class Confirmation:
    event_id: str
    guest: int
    confirmation: bool | None
    reminders: list[int]
