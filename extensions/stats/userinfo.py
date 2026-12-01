from collections.abc import Sequence
from typing import Any

import discord
from discord.ext import commands
from discord.utils import format_dt
from pycord import multicog as pycog

from extensions.moderation.models import Infractions
from extensions.moderation.repository import InfractionsRepository
from utils import Bot, ContainerPaginator, CustomLogger, Settings, SettingsEnum, StatTypeEnum, sec_to_readable

from .repository import UserStatsRepository


def _build_infraction_container(
    inf_member: discord.User | discord.Member, infraction: Infractions | Sequence[Infractions]
) -> discord.ui.DesignerView | ContainerPaginator:
    container: discord.ui.Container[Any] = discord.ui.Container(color=discord.Color.brand_red())
    container.add_text(f"## Infraction for {inf_member.global_name or inf_member.name}")
    if isinstance(infraction, Infractions):
        container.add_text(
            f"**Case ID:** {infraction.case_id}\n"
            f"**Infraction:** {infraction.infraction}\n"
            f"**Reason:** {infraction.reason}\n"
            f"**Date:** {format_dt(infraction.date, style='D')}\n"
        )
        return discord.ui.DesignerView(container)

    if not infraction:
        container.add_text("No infractions found.")
        return discord.ui.DesignerView(container)

    paginator = ContainerPaginator()
    pages_required = (len(infraction) + 4) // 5  # Show 5 infractions per page
    for i in range(pages_required):
        page_container: discord.ui.Container[Any] = discord.ui.Container(color=discord.Color.brand_red())
        page_container.add_text(f"## Infractions for {inf_member.global_name or inf_member.name}")
        for inf in infraction[i * 5 : (i + 1) * 5]:
            page_container.add_text(
                f"**Case ID:** {inf.case_id}\n"
                f"**Infraction:** {inf.infraction}\n"
                f"**Reason:** {inf.reason}\n"
                f"**Date:** {format_dt(inf.date, style='D')}\n"
            )
        paginator.add_page(page_container)
    return paginator


class InfractionButton(discord.ui.Button):
    def __init__(
        self, client: Bot, target: discord.Member, infractions_repo: InfractionsRepository | None = None
    ) -> None:
        self.client = client
        self.infractions_repo = infractions_repo or InfractionsRepository(client.db.session_maker)
        self.target = target
        super().__init__(label="View Infraction", style=discord.ButtonStyle.red)

    async def callback(self, interaction: discord.Interaction) -> None:
        infraction = await self.infractions_repo.get_infraction(None, self.target, self.target.guild)
        if not infraction:
            await interaction.response.send_message(
                "Something went wrong. There are no infractions for the selected target and guild",
                ephemeral=True,
            )
            return
        container_or_view = _build_infraction_container(self.target, infraction)
        if isinstance(container_or_view, ContainerPaginator):
            view: discord.ui.DesignerView = container_or_view.update_view()
        else:
            view = container_or_view
        await interaction.response.send_message(view=view, ephemeral=True)


def _can_view_private_info(
    author: discord.Member,
    target: discord.Member,
    team_role: Settings | None,
) -> bool:
    if author.id == target.id:
        return True
    if author.guild_permissions.administrator or author.guild_permissions.manage_guild:
        return True
    if team_role is not None:
        return any(role.id == team_role.value for role in author.roles)
    return False


class UserInfo(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.stats_repo = UserStatsRepository(self.client.db.session_maker)
        self.infractions_repo = InfractionsRepository(self.client.db.session_maker)

    @pycog.subcommand("user")
    @commands.slash_command(
        name="info",
        description="Get information about yourself or someone else.",
        contexts={discord.InteractionContextType.guild},
    )
    @discord.option(
        "member",
        description="The member to get information about.",
        required=False,
        input_type=discord.Member,
        parameter_name="cmd_member",
    )
    async def slash_test_command(
        self, ctx: discord.ApplicationContext, cmd_member: discord.Member | None = None
    ) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            await ctx.response.send_message("This command can only be used inside a server.", ephemeral=True)
            return

        target: discord.Member = cmd_member or ctx.author
        fetched = await ctx.guild.get_or_fetch(discord.Member, target.id, None)
        member: discord.Member = fetched if isinstance(fetched, discord.Member) else target

        team_role = await self.client.db.get_setting(SettingsEnum.TeamRole, ctx.guild)

        container: discord.ui.Container[Any] = discord.ui.Container()
        container.add_section(
            discord.ui.TextDisplay(content=f"## {member.global_name or member.name} Overview"),
            accessory=discord.ui.Thumbnail(
                url=member.display_avatar.url,
            ),
        )

        if _can_view_private_info(ctx.author, member, team_role):
            container.add_separator()
            voice_time = await self.stats_repo.get_user_stat_total(member, StatTypeEnum.VoiceTime, ctx.guild)
            messages_sent = await self.stats_repo.get_user_stat_total(member, StatTypeEnum.MessagesSent, ctx.guild)
            commands_used = await self.stats_repo.get_user_stat_total(member, StatTypeEnum.CommandsUsed, ctx.guild)
            infractions = await self.infractions_repo.get_infraction(None, member, ctx.guild)
            if isinstance(infractions, Infractions):
                infraction_count = 1
            elif infractions:
                infraction_count = len(infractions)
            else:
                infraction_count = 0
            container.add_text(
                f"Voice time 🎤: {sec_to_readable(voice_time or 0)}\n"
                f"Messages sent 💬: {messages_sent or '0'}\n"
                f"Commands used ⚡: {commands_used or '0'}\n"
                f"Infractions 🚨: {infraction_count}"
            )
            if infraction_count > 0:
                container.add_section(
                    discord.ui.TextDisplay(content="See all infractions for this user"),
                    accessory=InfractionButton(
                        client=self.client, target=member, infractions_repo=self.infractions_repo
                    ),
                )

        joined_str = format_dt(member.joined_at, style="D") if member.joined_at is not None else "Unknown"
        container.add_text(
            f"User: {member.mention}\n"
            f"User ID: {member.id}\n"
            f"Top Role: {member.top_role.mention}\n"
            f"Joined server on: {joined_str}\n"
            f"Account created on: {format_dt(member.created_at, style='D')}"
        )

        await ctx.response.send_message(view=discord.ui.DesignerView(container), ephemeral=True)


def setup(client: Bot) -> None:
    client.add_cog(UserInfo(client))
