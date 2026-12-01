import discord
from discord.ext import commands

from utils import Bot, ButtonInfo, CustomLogger, Settings, SettingsEnum


async def _resolve_feedback_channel(client: Bot, guild: discord.Guild) -> discord.TextChannel | None:
    feedback_setting = await client.db.get_setting(SettingsEnum.FeedbackChannel, guild)
    if not isinstance(feedback_setting, Settings):
        return None
    channel = await guild.get_or_fetch(discord.TextChannel, feedback_setting.value, default=None)
    if isinstance(channel, discord.TextChannel):
        return channel
    return None


class FeedbackModal(discord.ui.Modal):
    def __init__(
        self,
        guild: discord.Guild,
        client: Bot,
        logger: CustomLogger | None = None,
        *args,
        **kwargs,
    ) -> None:
        self.guild: discord.Guild = guild
        self.client: Bot = client
        self.logger: CustomLogger = logger or client.logger
        super().__init__(*args, **kwargs)
        self.add_item(
            discord.ui.InputText(
                label="Ignore me",
                style=discord.InputTextStyle.short,
                value="Your feedback will be sent anonymous. This is useless if you share personal information.",
                required=False,
            )
        )
        self.add_item(
            discord.ui.InputText(
                label="Feedback",
                placeholder="Write your feedback here!",
                style=discord.InputTextStyle.long,
                max_length=4000,
                required=True,
            )
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        feedback_text = (self.children[1].value or "").strip()
        if not feedback_text:
            await interaction.respond("Feedback cannot be empty.", ephemeral=True)
            return

        feedback_channel = await _resolve_feedback_channel(self.client, self.guild)
        if feedback_channel is None:
            await interaction.respond(
                "Feedback channel is not configured or no longer available. Please contact an administrator.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Feedback",
            description=feedback_text,
            color=discord.Color.blurple(),
        )
        try:
            await feedback_channel.send(embeds=[embed])
        except (discord.Forbidden, discord.HTTPException) as exc:
            self.logger.warning(f"Failed to send feedback in guild {self.guild.id}: {exc}")
            await interaction.respond(
                "Failed to deliver your feedback. Please contact an administrator.",
                ephemeral=True,
            )
            return

        await interaction.respond(
            embeds=[embed],
            ephemeral=True,
            view=ButtonInfo("The embed you are seeing is sent to the administrators."),
        )


class Feedback(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    @commands.slash_command(
        name="feedback",
        description="Send feedback to the discord guild.",
        contexts={discord.InteractionContextType.guild},
    )
    @commands.cooldown(1, 60, commands.BucketType.user)
    async def feedback(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None:
            await ctx.respond("This command can only be used in a server.", ephemeral=True)
            return

        feedback_channel = await _resolve_feedback_channel(self.client, ctx.guild)
        if feedback_channel is None:
            await ctx.respond(
                "Feedback is not configured on this server. Please contact an administrator.",
                ephemeral=True,
            )
            return

        await ctx.response.send_modal(FeedbackModal(ctx.guild, self.client, self.logger, title="Feedback Modal"))


def setup(client: Bot) -> None:
    client.add_cog(Feedback(client))
