import aiohttp
import discord
from discord.ext import commands

from utils import Bot, CustomLogger

NO_API_URL = "https://naas.isalman.dev/no"
HTTP_TIMEOUT = aiohttp.ClientTimeout(total=10)


class Noooo(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    async def _fetch_reason(self) -> str | None:
        try:
            async with aiohttp.ClientSession(timeout=HTTP_TIMEOUT) as session:
                async with session.get(NO_API_URL) as response:
                    if response.status != 200:
                        self.logger.warning(f"Noooo API returned HTTP {response.status}")
                        return None
                    payload = await response.json()
                    reason = payload.get("reason") if isinstance(payload, dict) else None
                    return str(reason) if reason else None
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.logger.warning(f"Failed to fetch decline reason from Noooo API: {exc}")
            return None

    @commands.slash_command(
        name="noooo",
        description="Sends a kind decline message to the designated user",
        contexts={discord.InteractionContextType.guild},
    )
    @commands.cooldown(1, 10, commands.BucketType.user)
    @discord.option(
        "who",
        description="Who to send a kind no",
        required=True,
        input_type=discord.Member,
    )
    async def noooo(self, ctx: discord.ApplicationContext, who: discord.Member) -> None:
        if who.bot:
            await ctx.response.send_message("You cannot send a kind decline to a bot.", ephemeral=True)
            return

        reason = await self._fetch_reason()
        if not reason:
            await ctx.response.send_message(
                "Could not fetch a kind decline message right now. Please try again later.",
                ephemeral=True,
            )
            return

        dm_embed = discord.Embed(title="Kind Declination", color=discord.Color.brand_green())
        dm_embed.add_field(name="", value=reason)
        dm_embed.set_author(name=str(ctx.author), icon_url=ctx.author.display_avatar.url)

        try:
            await who.send(embed=dm_embed)
        except (discord.Forbidden, discord.HTTPException):
            await ctx.response.send_message(
                f"Could not deliver a direct message to {who.mention} (DMs may be disabled).",
                ephemeral=True,
            )
            return

        confirm_embed = discord.Embed(title="Kind Declination delivered", color=discord.Color.brand_green())
        confirm_embed.add_field(name="", value=reason)
        await ctx.response.send_message(embed=confirm_embed, ephemeral=True)


def setup(client: Bot) -> None:
    client.add_cog(Noooo(client))
