from collections.abc import Callable

import discord
from discord.ext import commands

from utils import Bot, CustomLogger, is_team

PurgeableChannel = discord.TextChannel | discord.Thread | discord.VoiceChannel | discord.StageChannel


def _build_purge_check(
    which: discord.User | discord.Member | discord.Role | None,
) -> Callable[[discord.Message], bool] | None:
    if which is None:
        return None
    if isinstance(which, discord.Role):
        role_id = which.id
        return lambda message: (
            isinstance(message.author, discord.Member) and any(r.id == role_id for r in message.author.roles)
        )
    target_id = which.id
    return lambda message: message.author.id == target_id


class MessagePurge(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    async def _purge_dm(self, channel: discord.DMChannel, amount: int) -> int:
        deleted_count = 0
        history_messages: list[discord.Message] = await channel.history(limit=amount).flatten()
        for message in history_messages:
            if message.author != self.client.user:
                continue
            try:
                await message.delete()
                deleted_count += 1
            except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
                self.logger.warning(f"Failed to delete DM message {message.id}: {exc}")
        return deleted_count

    @commands.slash_command(name="purge", description="Purge messages from a channel")
    @discord.option(
        "amount",
        description="The amount of messages to delete",
        default=100,
        min_value=1,
        max_value=100,
    )
    @discord.option(
        "which",
        description="Which messages to delete",
        required=False,
        input_type=discord.SlashCommandOptionType.mentionable,
    )
    @is_team()
    async def purge(
        self,
        ctx: discord.ApplicationContext,
        which: discord.User | discord.Member | discord.Role | None = None,
        amount: int = 100,
    ) -> None:
        """Purges messages from a channel."""
        if amount < 1 or amount > 100:
            await ctx.response.send_message("You can only delete between 1 and 100 messages at a time.", ephemeral=True)
            return

        await ctx.defer(ephemeral=True)
        channel = ctx.channel

        if isinstance(channel, discord.DMChannel):
            deleted_count = await self._purge_dm(channel, amount)
            await ctx.followup.send(f"Deleted {deleted_count} messages.", ephemeral=True)
            return

        if not isinstance(channel, (discord.TextChannel, discord.Thread, discord.VoiceChannel, discord.StageChannel)):
            await ctx.followup.send("Messages cannot be purged in this channel type.", ephemeral=True)
            return

        check = _build_purge_check(which)
        reason = f"{ctx.author.name} purged {channel.name}"
        try:
            if check is None:
                deleted_messages = await channel.purge(limit=amount, reason=reason)
            else:
                deleted_messages = await channel.purge(limit=amount, check=check, reason=reason)
        except (discord.Forbidden, discord.HTTPException) as exc:
            self.logger.warning(f"Failed to purge messages in channel {channel.id}: {exc}")
            await ctx.followup.send(
                "Failed to purge messages due to missing permissions or an API error.", ephemeral=True
            )
            return

        await ctx.followup.send(f"Deleted {len(deleted_messages)} messages.", ephemeral=True)


def setup(client: Bot) -> None:
    client.add_cog(MessagePurge(client))
