import discord
from discord.ext import commands
import pycord.multicog as pycog

from extensions.moderation._helpers import (
    confirm_moderation_action,
    send_ephemeral,
    validate_moderation_target,
)
from utils import (
    Bot,
    ButtonConfirm,
    CustomLogger,
    InfractionsEnum,
    is_team,
)


class Kick(commands.Cog):
    def __init__(self, client: Bot):
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    @pycog.subcommand("mod")
    @commands.slash_command(name="kick", description="Kicks a given member")
    @discord.guild_only()
    @is_team()
    @discord.option("member", description="The member you want to kick", input_type=discord.Member, required=True)
    @discord.option("reason", description="The reason for the kick", input_type=str, required=True)
    async def kick(
        self,
        ctx: discord.ApplicationContext,
        member: discord.Member,
        reason: str,
    ) -> None:
        error = validate_moderation_target(ctx, member, "kick")
        if error is not None:
            await send_ephemeral(ctx, error)
            return

        confirmed = await confirm_moderation_action(
            ctx,
            prompt=f"Do you really want to kick {member.mention}?",
            cancel_title="Kick cancelled!",
            confirm_cls=ButtonConfirm,
        )
        if not confirmed:
            return

        self.client.dispatch(
            "moderation_action",
            InfractionsEnum.Kick,
            member,
            ctx.guild,
            reason,
            ctx.author,
            ctx=ctx,
        )


def setup(client: Bot) -> None:
    client.add_cog(Kick(client))
