from __future__ import annotations

from typing import Any

import discord

from utils import Bot, ButtonConfirm, SettingsEnum


async def send_ephemeral(
    ctx: discord.ApplicationContext,
    content: str | None = None,
    *,
    embed: discord.Embed | None = None,
    view: discord.ui.View | None = None,
) -> discord.Interaction | discord.WebhookMessage | None:
    """Send an ephemeral response, falling back to followup when the interaction is already done."""
    kwargs: dict[str, Any] = {"ephemeral": True}
    if embed is not None:
        kwargs["embed"] = embed
    if view is not None:
        kwargs["view"] = view

    if ctx.response.is_done():
        if content is not None:
            return await ctx.followup.send(content, **kwargs)
        return await ctx.followup.send(**kwargs)
    if content is not None:
        return await ctx.response.send_message(content, **kwargs)
    return await ctx.response.send_message(**kwargs)


async def has_team_role(client: Bot, guild: discord.Guild | None, member: discord.Member) -> bool:
    """Return True if ``member`` holds the guild's configured ``SettingsEnum.TeamRole``."""
    if guild is None or getattr(client, "db", None) is None:
        return False
    try:
        team_role = await client.db.get_setting(setting=SettingsEnum.TeamRole, guild=guild)
        role_id = getattr(team_role, "value", None)
        if role_id is not None:
            return any(getattr(r, "id", None) == role_id for r in getattr(member, "roles", []))
    except Exception:
        pass
    return False


def _resolve_guild_member(
    guild: discord.Guild,
    target: discord.Member | discord.User,
) -> discord.Member | discord.User:
    """Upgrade a ``discord.User`` to a ``discord.Member`` when the user is cached in ``guild``."""
    if isinstance(target, discord.Member):
        return target
    fetched = guild.get_member(target.id)
    if isinstance(fetched, discord.Member):
        return fetched
    return target


def _check_role_hierarchy(
    guild: discord.Guild,
    caller: discord.Member,
    target: discord.Member,
    action_verb: str,
) -> str | None:
    """Check caller-vs-target and bot-vs-target role hierarchy for a guild member."""
    if caller.id != guild.owner_id and target.top_role >= caller.top_role:
        return f"You cannot {action_verb} {target.mention} because their top role is higher than or equal to yours."
    if guild.me is not None and target.top_role >= guild.me.top_role:
        return f"I cannot {action_verb} {target.mention} because their top role is higher than or equal to mine."
    return None


def validate_moderation_target(
    ctx: discord.ApplicationContext,
    target: discord.Member | discord.User,
    action_verb: str,
    *,
    allow_bot: bool = False,
) -> str | None:
    """Validate guild context, self/bot/owner guards, and role hierarchy.

    Returns an error message string if the action must be blocked, or ``None`` if valid.
    """
    guild = ctx.guild
    caller = ctx.author
    if guild is None or not isinstance(caller, discord.Member):
        return "This command can only be used inside a server."

    if target.id == caller.id:
        return f"You cannot {action_verb} yourself."

    if guild.me is not None and target.id == guild.me.id:
        return f"I cannot {action_verb} myself."

    if not allow_bot and target.bot:
        return f"I cannot {action_verb} a bot."

    if guild.owner_id is not None and target.id == guild.owner_id:
        return f"You cannot {action_verb} the server owner."

    resolved_target = _resolve_guild_member(guild, target)
    if isinstance(resolved_target, discord.Member):
        return _check_role_hierarchy(guild, caller, resolved_target, action_verb)

    return None


async def confirm_moderation_action(
    ctx: discord.ApplicationContext,
    prompt: str,
    cancel_title: str,
    *,
    confirm_cls: type[ButtonConfirm] = ButtonConfirm,
) -> bool:
    """Show an ephemeral confirmation prompt and return True only when explicitly confirmed."""
    view = confirm_cls(cancel_title=cancel_title)
    msg = await ctx.response.send_message(prompt, view=view, ephemeral=True)
    view.original_msg = msg  # type: ignore[assignment]
    await view.wait()
    return bool(view.value)
