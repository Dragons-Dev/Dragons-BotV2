import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
import inspect
import io
import time
from typing import Any, cast
import uuid as _uuid

import discord
from discord.ext import commands
from discord.utils import escape_markdown, get_or_fetch
from sqlalchemy.exc import IntegrityError

from utils import Bot, ButtonConfirm, CustomLogger, SettingsEnum

from .channel_exporter import MAX_ATTACHMENT_SIZE, export_and_archive_channel
from .models import Infractions, Modmail
from .repository import InfractionsRepository, ModmailRepository

__all__ = [
    "CloseModmailThreadView",
    "EndModmailView",
    "GuildSelectDropdown",
    "GuildSelectView",
    "ModMail",
    "ModerationQuickTicketView",
    "close_and_archive_modmail",
    "setup",
]

OWNER_WARN_COOLDOWN_SECONDS = 3600.0
_user_locks: dict[int, asyncio.Lock] = {}


def _get_user_lock(user_id: int) -> asyncio.Lock:
    lock = _user_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _user_locks[user_id] = lock
    return lock


def _log_warning(bot: Any, message: str) -> None:
    logger = getattr(bot, "logger", None)
    if logger is not None and hasattr(logger, "warning"):
        logger.warning(message)


async def _fetch_entity(obj: Any, attr: str, entity_id: int) -> Any:
    return await get_or_fetch(obj, attr, entity_id, default=None)  # type: ignore[call-overload]


def _first_int(uuid: str) -> int:
    """
    Converts a UUID to an integer which is less than or equal to 5.

    Args:
        uuid: A UUID string.

    Returns:
        An integer between 0 and 5.
    """
    for x in uuid:
        if x.isdigit():
            num = int(x)
            return num // 2 if num > 5 else num
    return 0


def _to_embed(msg: discord.Message, uuid: str, anonymous: bool) -> discord.Embed:
    """
    Converts a discord.Message to a discord.Embed.
    If anonymous is True, user identity is completely hidden.
    """
    if anonymous:
        num = _first_int(uuid)
        icon_url = f"https://cdn.discordapp.com/embed/avatars/{num}.png"
        author = discord.EmbedAuthor(name=f"Anon#{uuid[:7]}", icon_url=icon_url)
        footer = discord.EmbedFooter(text=f"UUID: {uuid}")
    else:
        author = discord.EmbedAuthor(
            name=msg.author.name,
            url=f"https://discord.id/?prefill={msg.author.id}",
            icon_url=msg.author.display_avatar.url,
        )
        footer = discord.EmbedFooter(text=f"Member ID: {msg.author.id}")

    return discord.Embed(
        author=author,
        color=discord.Color.dark_magenta(),
        description=msg.content,
        footer=footer,
        timestamp=msg.created_at,
    )


def _modmail_thread_name(mail: Modmail, user_name: str | None = None) -> str:
    """Returns the expected thread name for a modmail session."""
    if mail.anon:
        return f"Thread for Anon#{mail.uuid[:7]}"
    name = user_name or "Unknown"
    return f"Thread for {escape_markdown(name)}"


async def _get_thread_by_id(
    bot: Bot,
    guild: discord.Guild,
    modmail_channel: discord.TextChannel | None,
    thread_id: int | None,
) -> discord.Thread | None:
    """Fetches or resolves a thread by its thread_id."""
    if thread_id is None:
        return None
    thread = guild.get_thread(thread_id)
    if thread is not None:
        return thread
    fetched = await _fetch_entity(bot, "channel", thread_id)
    if fetched is not None:
        return fetched
    if modmail_channel is not None and hasattr(modmail_channel, "threads"):
        return discord.utils.get(modmail_channel.threads, id=thread_id)
    return None


def _find_thread_by_name(
    modmail_channel: discord.TextChannel | None,
    target_name: str | None,
) -> discord.Thread | None:
    """Searches active unarchived/unlocked threads in modmail channel by name."""
    if modmail_channel is None or target_name is None or not hasattr(modmail_channel, "threads"):
        return None
    for th in modmail_channel.threads:
        if th.name == target_name and not th.archived and not th.locked:
            return th
    return None


async def _resolve_modmail_thread(
    bot: Bot,
    mail: Modmail,
    guild: discord.Guild,
    modmail_channel: discord.TextChannel | None,
) -> discord.Thread | None:
    """Finds the Discord thread for an active modmail session by thread_id or name fallback."""
    thread = await _get_thread_by_id(bot, guild, modmail_channel, mail.thread_id)
    if thread is not None:
        return thread

    user_name = None
    if not mail.anon:
        user = await _fetch_entity(bot, "user", mail.user_id)
        user_name = user.name if user else None

    target_name = _modmail_thread_name(mail, user_name)
    return _find_thread_by_name(modmail_channel, target_name)


def _closure_message(mail: Modmail, closer: discord.User | discord.Member, closed_by_staff: bool) -> str:
    """Formats the closure announcement message preserving anonymity if anon is True."""
    if closed_by_staff:
        return f"{escape_markdown(closer.name)} has closed the conversation!"
    closer_name = f"Anon#{mail.uuid[:7]}" if mail.anon else escape_markdown(closer.name)
    return f"{closer_name} has closed the conversation!"


async def _send_closure_transcript(
    bot: Bot,
    modmail_channel: discord.TextChannel | None,
    thread_name: str,
    transcript_html: str | None,
    archive_id: int | None,
) -> None:
    """Posts exported HTML transcript file to modmail_channel if present."""
    if not transcript_html or modmail_channel is None:
        return
    safe_name = thread_name.replace("/", "_").replace("\\", "_").replace("\x00", "")
    filename = f"{safe_name}.html"
    file = discord.File(fp=io.BytesIO(transcript_html.encode("utf-8")), filename=filename)
    summary_msg = f"Modmail transcript for **{thread_name}** (Archive ID: `{archive_id}`)"
    try:
        await modmail_channel.send(content=summary_msg, file=file)
    except (discord.Forbidden, discord.HTTPException) as exc:
        _log_warning(bot, f"Failed to send closure transcript for {thread_name}: {exc}")


async def _notify_user_closure(bot: Bot, guild_name: str, user_id: int) -> None:
    """Sends a closure notification DM to the user when staff closes modmail."""
    user = await _fetch_entity(bot, "user", user_id)
    if user is None:
        return
    try:
        await user.send(f"Your modmail with **{escape_markdown(guild_name)}** has been closed by staff.")
    except (discord.Forbidden, discord.HTTPException) as exc:
        _log_warning(bot, f"Could not notify user {user_id} of modmail closure: {exc}")


async def _has_team_role(bot: Bot, guild: discord.Guild, member: discord.Member) -> bool:
    if not hasattr(bot, "db") or not hasattr(bot.db, "get_setting"):
        return False
    try:
        setting = await bot.db.get_setting(SettingsEnum.TeamRole, guild)
        if setting is None:
            return False
        team_role_id = setting[0].value if isinstance(setting, (tuple, list, Sequence)) else setting.value
        return any(getattr(r, "id", None) == team_role_id for r in getattr(member, "roles", []))
    except Exception as exc:
        _log_warning(bot, f"Failed to resolve TeamRole setting in guild {guild.id}: {exc}")
        return False


async def _can_close_modmail(
    bot: Bot,
    mail: Modmail,
    user: discord.User | discord.Member,
    guild: discord.Guild | None,
) -> bool:
    """Checks whether the user has permission to close the modmail session."""
    if user.id == mail.user_id:
        return True

    if guild is None:
        return False

    member: discord.Member | None = user if isinstance(user, discord.Member) else None
    if member is None and hasattr(guild, "get_member"):
        member = guild.get_member(user.id)
    if member is None and hasattr(guild, "get_or_fetch"):
        try:
            member = await _fetch_entity(guild, "member", user.id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            _log_warning(bot, f"Failed to fetch member {user.id} in guild {guild.id}: {exc}")

    if member is None:
        return False

    perms = getattr(member, "guild_permissions", None)
    if getattr(perms, "administrator", False):
        return True

    return await _has_team_role(bot, guild, member)


async def _resolve_closure_channel(bot: Bot, guild: discord.Guild) -> discord.TextChannel | None:
    try:
        setting = await bot.db.get_setting(SettingsEnum.ModmailChannel, guild)
        if setting is not None:
            return await _fetch_entity(guild, "channel", setting.value)
    except Exception as exc:
        _log_warning(bot, f"Failed to resolve ModmailChannel setting for guild {guild.id}: {exc}")
    return None


async def _archive_and_lock_thread(
    bot: Bot,
    mail: Modmail,
    closer: discord.User | discord.Member,
    guild: discord.Guild,
    modmail_channel: discord.TextChannel | None,
    thread: discord.Thread,
    closed_by_staff: bool,
) -> None:
    close_msg = _closure_message(mail, closer, closed_by_staff)
    try:
        await thread.send(close_msg)
    except (discord.Forbidden, discord.HTTPException) as exc:
        _log_warning(bot, f"Failed to send closure message to thread {thread.id}: {exc}")

    transcript_html, archive_id = await export_and_archive_channel(
        bot=bot,
        channel=thread,
        guild=guild,
        exported_by_id=closer.id,
    )
    await _send_closure_transcript(bot, modmail_channel, thread.name, transcript_html, archive_id)
    try:
        await thread.edit(locked=True, archived=True)
    except (discord.Forbidden, discord.HTTPException, discord.NotFound) as exc:
        _log_warning(bot, f"Failed to lock/archive thread {thread.id}: {exc}")


async def close_and_archive_modmail(
    bot: Bot,
    mail: Modmail,
    closer: discord.User | discord.Member,
    modmail_repo: ModmailRepository,
    closed_by_staff: bool = False,
) -> None:
    """
    Notifies thread, archives and exports HTML transcript, sends transcript file
    to modmail_channel, locks & archives thread, and deletes the Modmail DB record.
    """
    async with _get_user_lock(mail.user_id):
        guild = bot.get_guild(mail.guild_id)
        if guild is None:
            guild = await _fetch_entity(bot, "guild", mail.guild_id)
        if guild is None:
            await modmail_repo.delete_modmail(uuid=mail.uuid)
            return

        modmail_channel = await _resolve_closure_channel(bot, guild)
        thread = await _resolve_modmail_thread(bot, mail, guild, modmail_channel)
        if thread is not None:
            await _archive_and_lock_thread(bot, mail, closer, guild, modmail_channel, thread, closed_by_staff)

        await modmail_repo.delete_modmail(uuid=mail.uuid)

        if closed_by_staff:
            await _notify_user_closure(bot, guild.name, mail.user_id)


class CloseModmailThreadView(discord.ui.View):
    """Persistent view placed in the thread starter message for staff to close and archive."""

    def __init__(self, bot: Bot | None = None, modmail_repo: ModmailRepository | None = None):
        super().__init__(timeout=None)
        self.bot = bot
        self.modmail_repo = modmail_repo

    @discord.ui.button(
        label="Close & Archive Modmail",
        style=discord.ButtonStyle.danger,
        custom_id="modmail__close_thread_button",
    )
    async def close_thread_button(self, button: discord.ui.Button, interaction: discord.Interaction):
        if interaction.user is None:
            return
        bot: Bot = (
            self.bot if self.bot is not None else cast(Bot, getattr(interaction.client, "bot", interaction.client))
        )
        modmail_repo = self.modmail_repo or ModmailRepository(bot.db.session_maker)

        mail = await modmail_repo.get_modmail(thread_id=interaction.channel_id)
        if mail is None:
            return await interaction.response.send_message(
                "This modmail is already closed or could not be found.", ephemeral=True
            )

        guild = interaction.guild or bot.get_guild(mail.guild_id)
        if not await _can_close_modmail(bot, mail, interaction.user, guild):
            return await interaction.response.send_message(
                "You do not have permission to close this Modmail ticket.", ephemeral=True
            )

        await interaction.response.send_message("Closing and archiving modmail thread...", ephemeral=True)
        await close_and_archive_modmail(
            bot=bot,
            mail=mail,
            closer=interaction.user,
            modmail_repo=modmail_repo,
            closed_by_staff=True,
        )


class EndModmailView(discord.ui.View):
    def __init__(
        self, author: discord.User | discord.Member, client: Bot, modmail_repo: ModmailRepository | None = None
    ):
        super().__init__(timeout=30, disable_on_timeout=True)
        self.author = author
        self.client = client
        self.modmail_repo = modmail_repo or ModmailRepository(client.db.session_maker)

    @discord.ui.button(
        label="End Modmail",
        style=discord.ButtonStyle.blurple,
    )
    async def end_modmail(self, button: discord.ui.Button, interaction: discord.Interaction):
        mail = await self.modmail_repo.get_modmail(user=self.author)
        if mail is None:
            return await interaction.response.send_message("You are not chatting with any guild!", ephemeral=True)

        guild = self.client.get_guild(mail.guild_id)
        if guild is None:
            guild = await _fetch_entity(self.client, "guild", mail.guild_id)
        guild_name = guild.name if guild else "the guild"

        button.label = "Stopped Modmailing"
        button.disabled = True
        button.style = discord.ButtonStyle.success
        await interaction.edit(
            content=f"You've stopped mailing with **{escape_markdown(guild_name)}**!",
            view=self,
        )

        await close_and_archive_modmail(
            bot=self.client,
            mail=mail,
            closer=self.author,
            modmail_repo=self.modmail_repo,
            closed_by_staff=False,
        )


class GuildSelectDropdown(discord.ui.Select):
    def __init__(
        self,
        client_: Bot,
        author: discord.User | discord.Member,
        anonymous: bool,
        modmail_repo: ModmailRepository | None = None,
        guilds: Sequence[discord.Guild] | None = None,
    ):
        self.client = client_
        self.modmail_repo = modmail_repo or ModmailRepository(client_.db.session_maker)
        self.author = author
        self.anon = anonymous
        candidate_guilds = list(guilds) if guilds is not None else list(author.mutual_guilds)
        options = [discord.SelectOption(label=guild.name[:100], value=str(guild.id)) for guild in candidate_guilds[:25]]
        super().__init__(
            placeholder="Choose the guild to modmail with!",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        if not self.values:
            return
        response = int(str(self.values[0]))
        async with _get_user_lock(self.author.id):
            mail = await self.modmail_repo.get_modmail(user=self.author)
            if mail:
                response = mail.guild_id
            guild = self.client.get_guild(response)
            if guild is None:
                guild = await _fetch_entity(self.client, "guild", response)
            if guild and mail and mail.guild_id == guild.id:
                view = EndModmailView(self.author, self.client, self.modmail_repo)
                await interaction.response.send_message(
                    f"You are still chatting with **{escape_markdown(guild.name)}**", view=view, ephemeral=True
                )
            elif guild:
                uuid = str(_uuid.uuid4())
                try:
                    await self.modmail_repo.create_modmail(self.author, guild, uuid, self.anon)
                except IntegrityError:
                    await interaction.response.send_message(
                        "You already have an active modmail session!", ephemeral=True
                    )
                    return
                await interaction.response.send_message(
                    f"You are now chatting with **{escape_markdown(guild.name)}**!", ephemeral=True
                )


class GuildSelectView(discord.ui.View):
    def __init__(
        self,
        client: Bot,
        author: discord.User | discord.Member,
        anonymous: bool,
        modmail_repo: ModmailRepository | None = None,
        guilds: Sequence[discord.Guild] | None = None,
    ):
        super().__init__(timeout=30, disable_on_timeout=True)
        self.add_item(GuildSelectDropdown(client, author, anonymous, modmail_repo, guilds=guilds))


def _is_interaction_done(interaction: discord.Interaction) -> bool:
    resp = getattr(interaction, "response", None)
    if resp is None:
        return False
    try:
        is_done = getattr(resp, "is_done", None)
        if callable(is_done):
            res = is_done()
            if isinstance(res, bool):
                return res
        defer = getattr(resp, "defer", None)
        return bool(getattr(defer, "called", False))
    except Exception:
        return False


def _resolve_info_text(custom_text: str | None, base_text: str, message: discord.Message | None) -> str:
    default_text = "A copy of this was sent to the log channel and was stored in the database!"
    text = custom_text or base_text
    if text != default_text and text:
        return text
    embeds = getattr(message, "embeds", None) or []
    if any(getattr(embed, "title", None) == "Message context" for embed in embeds):
        return "You were warned due to the message above."
    return text


async def _create_ticket_thread(
    modmail_channel: discord.TextChannel, name: str, bot: Any = None
) -> discord.Thread | None:
    target_name = f"Thread for {escape_markdown(name)}"
    create_fn = getattr(modmail_channel, "create_thread", None)
    if callable(create_fn):
        try:
            return await create_fn(name=target_name, auto_archive_duration=4320)
        except TypeError:
            return await create_fn(name=target_name)
        except (discord.Forbidden, discord.HTTPException) as exc:
            _log_warning(bot, f"Failed to create ticket thread {target_name}: {exc}")
            return None

    send_fn = getattr(modmail_channel, "send", None)
    if callable(send_fn):
        try:
            msg = await send_fn(f"Creating {target_name}")
            if hasattr(msg, "create_thread"):
                return await msg.create_thread(name=target_name, auto_archive_duration=4320)
        except (discord.Forbidden, discord.HTTPException) as exc:
            _log_warning(bot, f"Failed to create ticket thread via starter message for {target_name}: {exc}")
            return None
    return None


async def _defer_interaction(interaction: discord.Interaction) -> None:
    resp = getattr(interaction, "response", None)
    defer_fn = getattr(resp, "defer", None)
    if callable(defer_fn):
        try:
            res = defer_fn(ephemeral=True)
            if inspect.isawaitable(res):
                await res
        except (discord.InteractionResponded, discord.HTTPException, discord.NotFound):
            pass


class ModerationQuickTicketView(discord.ui.View):
    """Persistent view attached to moderation DMs allowing quick ticket creation."""

    def __init__(
        self,
        info_text: str = "A copy of this was sent to the log channel and was stored in the database!",
        bot: Bot | None = None,
        infractions_repo: InfractionsRepository | None = None,
        modmail_repo: ModmailRepository | None = None,
    ):
        super().__init__(timeout=None)
        self.info_text = info_text
        self._custom_info_text = (
            info_text
            if info_text != "A copy of this was sent to the log channel and was stored in the database!"
            else None
        )
        self.bot = bot
        self.infractions_repo = infractions_repo
        self.modmail_repo = modmail_repo
        if self.children and isinstance(self.children[0], discord.ui.Button):
            self.children[0].label = ""

    def _build_opened_ticket_view(
        self,
        client: Bot,
        modmail_repo: ModmailRepository,
    ) -> "ModerationQuickTicketView":
        """Creates a fresh view instance with the ticket button disabled so the persistent singleton is never mutated."""
        opened_view = ModerationQuickTicketView(
            info_text=self.info_text,
            bot=client,
            infractions_repo=self.infractions_repo,
            modmail_repo=modmail_repo,
        )
        for child in opened_view.children:
            if isinstance(child, discord.ui.Button) and child.custom_id == "mod_quick_ticket__open_button":
                child.label = "Ticket Opened"
                child.disabled = True
        return opened_view

    def _get_client_and_repos(
        self, interaction: discord.Interaction
    ) -> tuple[Bot, InfractionsRepository | None, ModmailRepository | None]:
        client: Bot = (
            self.bot if self.bot is not None else cast(Bot, getattr(interaction.client, "bot", interaction.client))
        )
        infractions_repo = self.infractions_repo
        if infractions_repo is None and hasattr(client, "db") and hasattr(client.db, "session_maker"):
            infractions_repo = InfractionsRepository(client.db.session_maker)
        modmail_repo = self.modmail_repo
        if modmail_repo is None and hasattr(client, "db") and hasattr(client.db, "session_maker"):
            modmail_repo = ModmailRepository(client.db.session_maker)
        return client, infractions_repo, modmail_repo

    @staticmethod
    def _extract_case_id(interaction: discord.Interaction) -> int | None:
        if not interaction.message or not interaction.message.embeds:
            return None
        footer = interaction.message.embeds[0].footer
        if not footer or not footer.text or "Case ID:" not in footer.text:
            return None
        try:
            raw_id = footer.text.split("Case ID:")[1].strip().split()[0]
            return int(raw_id)
        except (ValueError, IndexError):
            return None

    @staticmethod
    async def _fetch_infraction(infractions_repo: InfractionsRepository | None, case_id: int) -> Infractions | None:
        if infractions_repo is None:
            return None
        infraction = await infractions_repo.get_infraction(case_id=case_id, user=None)
        if isinstance(infraction, (list, tuple, Sequence)):
            infraction = infraction[0] if infraction else None
        return infraction if isinstance(infraction, Infractions) else None

    @staticmethod
    async def _resolve_guild(client: Bot, guild_id: int) -> discord.Guild | None:
        guild = None
        if hasattr(client, "get_or_fetch"):
            try:
                guild = await client.get_or_fetch(discord.Guild, guild_id, default=None)
            except (TypeError, AttributeError):
                pass
        if guild is None and hasattr(client, "get_guild"):
            guild = client.get_guild(guild_id)
        return guild

    @staticmethod
    async def _send_ephemeral(
        interaction: discord.Interaction,
        content: str,
        *,
        view: discord.ui.View | None = None,
        embed: discord.Embed | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {"ephemeral": True}
        if view is not None:
            kwargs["view"] = view
        if embed is not None:
            kwargs["embed"] = embed

        sender = interaction.followup.send if _is_interaction_done(interaction) else interaction.response.send_message
        res = sender(content, **kwargs)
        if inspect.isawaitable(res):
            await res

    async def _check_existing_mail(
        self,
        interaction: discord.Interaction,
        client: Bot,
        modmail_repo: ModmailRepository | None,
    ) -> bool:
        if modmail_repo is None or interaction.user is None:
            return False
        existing_mail = await modmail_repo.get_modmail(user=interaction.user)
        if existing_mail is None:
            return False

        target_guild = await self._resolve_guild(client, existing_mail.guild_id)
        guild_name = target_guild.name if target_guild else str(existing_mail.guild_id)
        view = EndModmailView(interaction.user, client, modmail_repo)
        await self._send_ephemeral(
            interaction,
            f"You already have an open modmail session with **{escape_markdown(guild_name)}**!",
            view=view,
        )
        return True

    @staticmethod
    async def _resolve_modmail_channel(client: Bot, guild: discord.Guild) -> discord.TextChannel | None:
        setting = None
        if hasattr(client, "db") and hasattr(client.db, "get_setting"):
            try:
                setting = await client.db.get_setting(SettingsEnum.ModmailChannel, guild)
            except Exception as exc:
                _log_warning(client, f"Failed to fetch ModmailChannel setting for guild {guild.id}: {exc}")
                setting = None

        if not setting:
            return None

        channel_id = setting[0].value if isinstance(setting, (tuple, list, Sequence)) else setting.value
        modmail_channel: discord.TextChannel | None = None
        if hasattr(guild, "get_or_fetch"):
            try:
                modmail_channel = await guild.get_or_fetch(discord.TextChannel, channel_id, default=None)
            except (TypeError, AttributeError):
                pass
        if modmail_channel is None and hasattr(guild, "get_channel"):
            fetched = guild.get_channel(channel_id)
            if isinstance(fetched, discord.TextChannel):
                modmail_channel = fetched
        return modmail_channel

    async def _create_quick_ticket(
        self,
        interaction: discord.Interaction,
        client: Bot,
        modmail_repo: ModmailRepository,
        guild: discord.Guild,
        modmail_channel: discord.TextChannel,
        case_id: int,
        infraction: Infractions,
    ) -> None:
        if interaction.user is None:
            return
        thread = await _create_ticket_thread(modmail_channel, interaction.user.name, bot=client)
        if thread is None:
            await self._send_ephemeral(interaction, "Failed to create a ticket thread. Please try again later.")
            return

        ticket_uuid = str(_uuid.uuid4())
        try:
            await modmail_repo.create_modmail(
                user=interaction.user,
                guild=guild,
                uuid=ticket_uuid,
                anonymous=False,
                thread_id=thread.id,
            )
        except IntegrityError:
            await self._send_ephemeral(interaction, "You already have an open modmail session!")
            return

        context_embed = discord.Embed(
            title=f"Moderation Ticket — Case #{case_id} ({infraction.infraction})",
            color=discord.Color.dark_magenta(),
            timestamp=datetime.now(UTC),
        )
        context_embed.add_field(
            name="User",
            value=f"{interaction.user.mention} ({interaction.user.name})",
            inline=False,
        )
        context_embed.add_field(
            name="Reason",
            value=infraction.reason or "No reason provided",
            inline=False,
        )
        context_embed.set_footer(text=f"Member ID: {interaction.user.id}")

        embeds = [context_embed]
        msg_embeds = getattr(getattr(interaction, "message", None), "embeds", None)
        if msg_embeds and len(msg_embeds) > 1:
            embeds.extend(msg_embeds[1:])

        await thread.send(embeds=embeds, view=CloseModmailThreadView(client, modmail_repo))

        disabled_view = self._build_opened_ticket_view(client, modmail_repo)
        try:
            if interaction.message:
                await interaction.message.edit(view=disabled_view)
        except (discord.Forbidden, discord.HTTPException, discord.NotFound) as exc:
            _log_warning(client, f"Failed to disable quick ticket button on DM message: {exc}")

        await self._send_ephemeral(
            interaction,
            f"Your modmail ticket with **{escape_markdown(guild.name)}** has been opened! "
            "You can now type messages directly in this DM to communicate with staff.",
        )

    @discord.ui.button(
        label="",
        emoji="ℹ️",
        style=discord.ButtonStyle.grey,
        custom_id="mod_quick_ticket__info_button",
    )
    async def info_button(self, button: discord.ui.Button, interaction: discord.Interaction):
        text = _resolve_info_text(self._custom_info_text, self.info_text, interaction.message)
        await self._send_ephemeral(interaction, text)

    @discord.ui.button(
        label="Open Modmail Ticket",
        emoji="🎫",
        style=discord.ButtonStyle.primary,
        custom_id="mod_quick_ticket__open_button",
    )
    async def open_ticket_button(self, button: discord.ui.Button, interaction: discord.Interaction):
        if interaction.user is None:
            return
        await _defer_interaction(interaction)
        client, infractions_repo, modmail_repo = self._get_client_and_repos(interaction)

        case_id = self._extract_case_id(interaction)
        if case_id is None:
            return await self._send_ephemeral(interaction, "Could not find the moderation case in the database.")

        infraction = await self._fetch_infraction(infractions_repo, case_id)
        if infraction is None:
            return await self._send_ephemeral(interaction, "Could not find the moderation case in the database.")

        if infraction.user_id != interaction.user.id:
            return await self._send_ephemeral(
                interaction, "You are not authorized to open a ticket for this moderation case."
            )

        guild = await self._resolve_guild(client, infraction.guild)
        if guild is None:
            return await self._send_ephemeral(
                interaction, "Could not find the server associated with this moderation case."
            )

        async with _get_user_lock(interaction.user.id):
            if await self._check_existing_mail(interaction, client, modmail_repo):
                return

            modmail_channel = await self._resolve_modmail_channel(client, guild)
            if modmail_channel is None:
                return await self._send_ephemeral(
                    interaction, f"Modmail is not configured on **{escape_markdown(guild.name)}**."
                )

            if modmail_repo is None:
                return await self._send_ephemeral(interaction, "Database error: modmail repository is unavailable.")

            await self._create_quick_ticket(
                interaction=interaction,
                client=client,
                modmail_repo=modmail_repo,
                guild=guild,
                modmail_channel=modmail_channel,
                case_id=case_id,
                infraction=infraction,
            )


class ModMail(commands.Cog):
    def __init__(self, client: Bot, modmail_repo: ModmailRepository | None = None):
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.modmail_repo = modmail_repo or ModmailRepository(self.client.db.session_maker)
        self._owner_warn_cooldowns: dict[int, float] = {}

    @commands.Cog.listener("on_ready", once=True)
    async def on_ready(self):
        self.client.add_view(CloseModmailThreadView(self.client, self.modmail_repo))
        self.client.add_view(ModerationQuickTicketView(bot=self.client, modmail_repo=self.modmail_repo))

    modmail_group = discord.SlashCommandGroup(
        "modmail",
        contexts={
            discord.InteractionContextType.guild,
            discord.InteractionContextType.bot_dm,
            discord.InteractionContextType.private_channel,
        },
    )

    async def _get_configured_mutual_guilds(self, author: discord.User | discord.Member) -> list[discord.Guild]:
        mutual = list(getattr(author, "mutual_guilds", []))
        if not mutual:
            return []
        if not hasattr(self.client, "db") or not hasattr(self.client.db, "get_setting"):
            return mutual[:25]
        configured: list[discord.Guild] = []
        for guild in mutual:
            setting = await self.client.db.get_setting(SettingsEnum.ModmailChannel, guild)
            if setting is not None:
                configured.append(guild)
                if len(configured) >= 25:
                    break
        return configured

    @modmail_group.command(name="create", description="Start a new modmail chat.")
    @discord.commands.option(
        name="anonymous", description="Do you want to be anonymous in this modmail?", input_type=bool, default=False
    )
    async def create_modmail(self, ctx: discord.ApplicationContext, anonymous: bool):
        async with _get_user_lock(ctx.author.id):
            mail = await self.modmail_repo.get_modmail(user=ctx.author)
            if mail:
                guild: discord.Guild | None = await _fetch_entity(self.client, "guild", mail.guild_id)
                guild_name = guild.name if guild else str(mail.guild_id)
                view = EndModmailView(ctx.author, self.client, self.modmail_repo)
                msg = (
                    "You are still chatting with this guild!"
                    if ctx.guild and ctx.guild.id == mail.guild_id
                    else f"You are still chatting with **{escape_markdown(guild_name)}**!"
                )
                return await ctx.response.send_message(msg, view=view, ephemeral=True)

            if ctx.guild:
                uuid = str(_uuid.uuid4())
                try:
                    await self.modmail_repo.create_modmail(ctx.author, ctx.guild, uuid, anonymous)
                except IntegrityError:
                    return await ctx.response.send_message(
                        "You already have an active modmail session!", ephemeral=True
                    )
                return await ctx.response.send_message(
                    "A new modmail will be created. Please check your DM's", ephemeral=True
                )

            available_guilds = await self._get_configured_mutual_guilds(ctx.author)
            if not available_guilds:
                return await ctx.response.send_message(
                    "No mutual servers with Modmail configured were found.", ephemeral=True
                )
            select_view = GuildSelectView(
                self.client, ctx.author, anonymous, self.modmail_repo, guilds=available_guilds
            )
            return await ctx.response.send_message(
                "With which guild do you want to modmail?", ephemeral=True, view=select_view
            )

    @modmail_group.command(name="end", description="Stop a modmail chat.")
    async def end_modmail(self, ctx: discord.ApplicationContext):
        mail = await self.modmail_repo.get_modmail(user=ctx.author)
        if mail is None or mail.user_id is None:
            return await ctx.response.send_message("You are not chatting with any guild!", ephemeral=True)

        guild: discord.Guild | None = await _fetch_entity(self.client, "guild", mail.guild_id)
        guild_name = guild.name if guild else "the guild"
        view = ButtonConfirm(cancel_title=f"You continue to mail with **{escape_markdown(guild_name)}**!")
        msg = await ctx.response.send_message(
            f"Do you really want to stop mailing with **{escape_markdown(guild_name)}**?", view=view, ephemeral=True
        )
        view.original_msg = msg
        await view.wait()
        if view.value is None or not view.value:
            return

        await close_and_archive_modmail(
            bot=self.client,
            mail=mail,
            closer=ctx.author,
            modmail_repo=self.modmail_repo,
            closed_by_staff=False,
        )
        await ctx.followup.send(
            f"You've stopped mailing with **{escape_markdown(guild_name)}**!",
            ephemeral=True,
        )

    @modmail_group.command(name="close", description="Close and archive a modmail thread.")
    async def close_modmail(self, ctx: discord.ApplicationContext):
        mail = None
        closed_by_staff = False

        if ctx.guild:
            if ctx.channel is None:
                return await ctx.response.send_message(
                    "No active modmail session or thread found to close!", ephemeral=True
                )
            mail = await self.modmail_repo.get_modmail(thread_id=ctx.channel.id)
            if mail is not None:
                closed_by_staff = ctx.author.id != mail.user_id
        else:
            mail = await self.modmail_repo.get_modmail(user=ctx.author)

        if mail is None:
            return await ctx.response.send_message(
                "No active modmail session or thread found to close!", ephemeral=True
            )

        if not await _can_close_modmail(self.client, mail, ctx.author, ctx.guild):
            return await ctx.response.send_message(
                "You do not have permission to close this Modmail ticket.", ephemeral=True
            )

        await ctx.response.send_message("Closing and archiving modmail...", ephemeral=True)
        await close_and_archive_modmail(
            bot=self.client,
            mail=mail,
            closer=ctx.author,
            modmail_repo=self.modmail_repo,
            closed_by_staff=closed_by_staff,
        )

    async def _lookup_mail_from_footer(self, footer: str, guild_id: int) -> Modmail | None:
        if footer.startswith("UUID: "):
            return await self.modmail_repo.get_modmail(
                uuid=footer.removeprefix("UUID: ").strip(),
                guild_id=guild_id,
            )
        if footer.startswith("Member ID: "):
            user_id_str = footer.removeprefix("Member ID: ").strip()
            if user_id_str.isdigit():
                return await self.modmail_repo.get_modmail(
                    user=discord.Object(id=int(user_id_str)),
                    guild_id=guild_id,
                )
        return None

    async def _find_mail_fallback(self, thread: discord.Thread) -> Modmail | None:
        if not hasattr(thread, "history") or self.client.user is None or thread.guild is None:
            return None
        bot_id = self.client.user.id
        thread_guild_id = thread.guild.id
        async for message in thread.history(limit=50):
            if message.author is None or message.author.id != bot_id:
                continue
            if not message.embeds or not message.embeds[0].footer or not message.embeds[0].footer.text:
                continue
            mail = await self._lookup_mail_from_footer(message.embeds[0].footer.text, thread_guild_id)
            if mail is not None and mail.guild_id == thread_guild_id:
                await self.modmail_repo.update_thread_id(mail.uuid, thread.id)
                mail.thread_id = thread.id
                return mail
        return None

    async def _handle_guild_message(self, msg: discord.Message) -> None:
        if msg.guild is None:
            return
        if not isinstance(msg.channel, discord.Thread) and getattr(msg.channel, "type", None) not in (
            discord.ChannelType.public_thread,
            discord.ChannelType.private_thread,
        ):
            return

        setting = await self.client.db.get_setting(SettingsEnum.ModmailChannel, msg.guild)
        if setting is None:
            return

        parent_id = getattr(msg.channel, "parent_id", None)
        parent = getattr(msg.channel, "parent", None)
        if parent_id is None and parent is not None:
            parent_id = getattr(parent, "id", None)
        if parent_id is None or parent_id != setting.value:
            return

        mail = await self.modmail_repo.get_modmail(thread_id=msg.channel.id)
        if mail is None and isinstance(msg.channel, discord.Thread):
            mail = await self._find_mail_fallback(msg.channel)
        if mail is None or mail.guild_id != msg.guild.id:
            return

        user = await _fetch_entity(self.client, "user", mail.user_id)
        if user is None:
            await msg.reply("User could not be found!\nMaybe they've deleted their account.")
            return

        files = [await att.to_file() for att in msg.attachments]
        embed = discord.Embed(
            author=discord.EmbedAuthor(name=msg.author.name, icon_url=msg.author.display_avatar.url),
            color=discord.Color.dark_magenta(),
            description=msg.content,
            footer=discord.EmbedFooter(text=f"Member ID: {msg.author.id}"),
            timestamp=msg.created_at,
        )
        try:
            await user.send(embed=embed, files=files)
        except discord.Forbidden:
            await msg.reply("Could not deliver message: the user has DMs disabled or blocked the bot.")
        except discord.HTTPException as exc:
            self.logger.warning(f"Failed to forward staff message to user {mail.user_id}: {exc}")
            await msg.reply("Failed to deliver message to the user due to a Discord error.")

    async def _get_or_create_thread(
        self,
        mail: Modmail,
        guild: discord.Guild,
        modmail_channel: discord.TextChannel,
        author: discord.User | discord.Member,
    ) -> tuple[discord.Thread, bool]:
        thread = await _get_thread_by_id(self.client, guild, modmail_channel, mail.thread_id)
        if thread is not None and not thread.archived and not thread.locked:
            return thread, False

        target_name = _modmail_thread_name(mail, author.name)
        existing = _find_thread_by_name(modmail_channel, target_name)
        if existing is not None:
            await self.modmail_repo.update_thread_id(mail.uuid, existing.id)
            mail.thread_id = existing.id
            return existing, False

        start_msg = await modmail_channel.send(f"Creating {target_name}")
        new_thread = await start_msg.create_thread(name=target_name, auto_archive_duration=4320)
        await self.modmail_repo.update_thread_id(mail.uuid, new_thread.id)
        mail.thread_id = new_thread.id
        return new_thread, True

    async def _notify_owner_outdated_channel(self, guild: discord.Guild) -> None:
        if not guild.owner:
            return
        now = time.monotonic()
        last_warned = self._owner_warn_cooldowns.get(guild.id)
        if last_warned is not None and (now - last_warned) < OWNER_WARN_COOLDOWN_SECONDS:
            return
        self._owner_warn_cooldowns[guild.id] = now
        try:
            await guild.owner.send("Your modmail setting is outdated, please update it!")
        except (discord.Forbidden, discord.HTTPException) as exc:
            self.logger.warning(f"Could not notify owner of guild {guild.id} about outdated modmail channel: {exc}")

    async def _validate_dm_attachments(self, msg: discord.Message) -> bool:
        for attachment in msg.attachments:
            if attachment.size is not None and attachment.size >= MAX_ATTACHMENT_SIZE:
                await msg.channel.send(
                    f"## Error\nYour file ({escape_markdown(attachment.filename)}) is to large to be send!\n"
                    "Maximum to be sent are 10MB"
                )
                return False
        return True

    async def _handle_dm_message(self, msg: discord.Message) -> None:
        mail = await self.modmail_repo.get_modmail(user=msg.author)
        if mail is None:
            await msg.author.send(f"If you want to modmail with someone please use first {self.create_modmail.mention}")
            return

        guild: discord.Guild | None = await _fetch_entity(self.client, "guild", mail.guild_id)
        if guild is None:
            return

        if not await self._validate_dm_attachments(msg):
            return

        try:
            modmail_setting = await self.client.db.get_setting(SettingsEnum.ModmailChannel, guild)
        except AttributeError:
            modmail_setting = None

        if not modmail_setting:
            await msg.author.send(
                "This feature is not set up in the guild you are trying to chat with.\n"
                "-# You'll have to contact the mods or owner directly and let them enable this feature for you!",
                delete_after=20,
            )
            return

        modmail_channel: discord.TextChannel | None = await _fetch_entity(guild, "channel", modmail_setting.value)
        if modmail_channel is None:
            await self._notify_owner_outdated_channel(guild)
            return

        thread, is_new = await self._get_or_create_thread(mail, guild, modmail_channel, msg.author)
        files = [await att.to_file() for att in msg.attachments]
        embed = _to_embed(msg, mail.uuid, mail.anon)
        if is_new:
            await thread.send(
                embed=embed,
                files=files,
                view=CloseModmailThreadView(self.client, self.modmail_repo),
            )
        else:
            await thread.send(embed=embed, files=files)

    @commands.Cog.listener("on_message")
    async def on_modmail(self, msg: discord.Message):
        if msg.author.bot:
            return
        if msg.guild:
            await self._handle_guild_message(msg)
        else:
            await self._handle_dm_message(msg)


def setup(client: Bot):
    client.add_cog(ModMail(client))
