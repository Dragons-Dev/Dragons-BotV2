from collections.abc import Callable
from datetime import timedelta

import discord
from discord.ext import commands
import pycord.multicog as pycog

from extensions.moderation._helpers import send_ephemeral, validate_moderation_target
from utils import Bot, CustomLogger, InfractionsEnum, is_team

MAX_TIMEOUT_DURATION = timedelta(days=28)

TIMEOUT_CHOICES = [
    "10s",
    "30s",
    "1m",
    "5m",
    "10m",
    "30m",
    "1h",
    "2h",
    "12h",
    "1d",
    "1w",
    "2w",
    "4w",
]

_DURATION_PARSERS: dict[str, Callable[[int], timedelta]] = {
    "s": lambda v: timedelta(seconds=v),
    "m": lambda v: timedelta(minutes=v),
    "h": lambda v: timedelta(hours=v),
    "d": lambda v: timedelta(days=v),
    "w": lambda v: timedelta(days=27, hours=23, minutes=59) if v == 4 else timedelta(weeks=v),
}


def _parse_duration(length: str, logger: CustomLogger | None = None) -> timedelta:
    """Parse a compact duration string (e.g. '10m', '4w') within Discord's 28-day timeout limit."""
    if not length or len(length) < 2 or not length[:-1].isdigit():
        if logger is not None:
            logger.warning(f"Invalid duration provided: {length}")
        raise ValueError(f"Invalid timeout duration: {length!r}")

    parser = _DURATION_PARSERS.get(length[-1])
    if parser is None:
        if logger is not None:
            logger.warning(f"Invalid duration unit provided: {length}")
        raise ValueError(f"Invalid timeout duration unit: {length!r}")

    amount = int(length[:-1])
    if amount <= 0:
        raise ValueError(f"Timeout duration must be positive: {length!r}")

    duration = parser(amount)
    if duration > MAX_TIMEOUT_DURATION:
        raise ValueError(f"Timeout duration exceeds maximum of 28 days: {length!r}")
    return duration


class Timeout(commands.Cog):
    def __init__(self, client: Bot):
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    @pycog.subcommand("mod")
    @commands.slash_command(name="timeout", description="Timeouts a given member for a given time")
    @discord.guild_only()
    @is_team()
    @discord.option("member", description="The member you want to timeout", input_type=discord.Member, required=True)
    @discord.option(
        "timeout_time",
        parameter_name="length",
        description="For how long the timeout will be",
        input_type=str,
        required=True,
        choices=TIMEOUT_CHOICES,
    )
    @discord.option("reason", description="The reason for the timeout", input_type=str, required=True)
    async def timeout(
        self,
        ctx: discord.ApplicationContext,
        member: discord.Member,
        length: str,
        reason: str,
    ) -> None:
        error = validate_moderation_target(ctx, member, "timeout")
        if error is not None:
            await send_ephemeral(ctx, error)
            return

        try:
            until = _parse_duration(length)
        except ValueError as exc:
            self.logger.warning(f"Invalid timeout duration provided by {ctx.author}: {exc}")
            await send_ephemeral(ctx, "Invalid timeout duration. Maximum allowed duration is 28 days.")
            return

        self.client.dispatch(
            "moderation_action",
            InfractionsEnum.Timeout,
            member,
            ctx.guild,
            reason,
            ctx.author,
            ctx=ctx,
            duration=until,
        )


def setup(client: Bot) -> None:
    client.add_cog(Timeout(client))
