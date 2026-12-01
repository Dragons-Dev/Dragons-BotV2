import discord
from discord.ext import commands

from utils import Bot, CommandDisabledError, CustomLogger, InsufficientPermission


def error_embed(title: str, description: str) -> discord.Embed:
    return discord.Embed(
        title=title,
        description=description,
        color=discord.Color.brand_red(),
        footer=discord.EmbedFooter(text="If you think this behavior is wrong please contact dtheicydragon on discord!"),
    )


def _build_error_embed(error: Exception, cmd_name: str) -> discord.Embed | None:
    if isinstance(error, CommandDisabledError):
        return error_embed(
            title="Command disabled",
            description=f"The command `/{cmd_name}` is disabled in this guild.",
        )
    if isinstance(error, InsufficientPermission):
        return error_embed(title="Insufficient Permission", description=str(error))
    if isinstance(error, commands.NotOwner):
        return error_embed(title="You are not the owner", description=str(error))
    if isinstance(error, commands.CommandOnCooldown):
        return error_embed(
            title="Command on cooldown",
            description=f"Please wait {error.retry_after:.1f}s before using `/{cmd_name}` again.",
        )
    if isinstance(error, (discord.CheckFailure, commands.CheckFailure)):
        return error_embed(
            title="Check failure",
            description=(
                f"A validation check failed. Most likely you do not have the correct permission to "
                f"execute `/{cmd_name}`."
            ),
        )
    return None


class ErrorHandler(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    async def _safe_respond(self, ctx: discord.ApplicationContext, embed: discord.Embed) -> None:
        try:
            await ctx.respond(embed=embed, ephemeral=True)
        except (discord.NotFound, discord.HTTPException) as send_exc:
            self.logger.warning(f"Failed to send error response: {send_exc}")

    @commands.Cog.listener("on_application_command_error")
    async def app_cmd_error(self, ctx: discord.ApplicationContext, exc: discord.DiscordException) -> None:
        if ctx.command is not None and ctx.command.has_error_handler():
            return

        error: Exception = exc.original if isinstance(exc, discord.ApplicationCommandInvokeError) else exc
        cmd_name = ctx.command.qualified_name if ctx.command is not None else "unknown"
        self.logger.warning(f"Command: /{cmd_name} | Exception: {error} ({type(error).__name__})")

        embed = _build_error_embed(error, cmd_name)
        if embed is not None:
            await self._safe_respond(ctx, embed)
            return

        self.logger.error(f"Unhandled exception in /{cmd_name}: {error}", exc_info=error)
        await self._safe_respond(
            ctx,
            error_embed(
                title="Unexpected Error",
                description="An unexpected error occurred while executing this command. Please try again later.",
            ),
        )


def setup(client: Bot) -> None:
    client.add_cog(ErrorHandler(client))
