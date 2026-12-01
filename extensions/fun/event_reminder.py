from datetime import datetime, timedelta
from enum import Enum
import typing as t

import discord
from discord.ext import commands, tasks
import pycord.multicog as pycog

from config import SERVER_TZ
from utils import Bot, CustomLogger, sec_to_readable

from .repository import EventRepository, GuildEvent

MAX_SELECT_OPTIONS = 25
MAX_SELECT_LABEL_LEN = 100
MAX_CUSTOM_ID_LEN = 100

InviteModeLiteral = t.Literal["OPEN", "CLOSED", "INVITE_ONLY"]

REMINDER_BUTTONS: dict[str, int] = {
    "1 Min": 60,
    "10 Min": 600,
    "1 Std": 3600,
    "1 Tag": 86400,
}


class InviteMode(Enum):
    OPEN = "OPEN"
    INVITE_ONLY = "INVITE_ONLY"
    CLOSED = "CLOSED"


def _default_event_repo(client: Bot) -> EventRepository:
    return EventRepository(client.db.session_maker, CustomLogger("EventReminder", client.boot_time))


def _normalize_event_time(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=SERVER_TZ)
    return dt.astimezone(SERVER_TZ)


def _parse_event_datetime(date_str: str, time_str: str) -> datetime:
    combined = f"{date_str.strip()} {time_str.strip()}"
    parsed = datetime.strptime(combined, "%d.%m.%Y %H:%M").replace(tzinfo=SERVER_TZ)
    if parsed < datetime.now(tz=SERVER_TZ):
        raise ValueError("Event time must be in the future.")
    return parsed


def _resolve_invite_mode(value: str) -> InviteModeLiteral:
    if value == InviteMode.OPEN.value:
        return "OPEN"
    if value == InviteMode.INVITE_ONLY.value:
        return "INVITE_ONLY"
    return "CLOSED"


def _event_choice_label(event: GuildEvent) -> str:
    return f"{event.name} | {event.time.strftime('%H:%M %d.%m.%Y')}"[:MAX_SELECT_LABEL_LEN]


def _event_select_option(event: GuildEvent) -> discord.SelectOption:
    return discord.SelectOption(label=_event_choice_label(event), value=event.id)


def _build_reminder_options(event: GuildEvent) -> list[discord.SelectOption]:
    event_time = _normalize_event_time(event.time)
    now = datetime.now(tz=SERVER_TZ)
    return [
        discord.SelectOption(label=label, value=str(seconds))
        for label, seconds in REMINDER_BUTTONS.items()
        if event_time > now + timedelta(seconds=seconds)
    ]


def _build_event_invite_embed(
    event: GuildEvent,
    *,
    time_local: datetime | None = None,
    color: discord.Color | None = None,
    header: str | None = None,
    footer: str = "Please confirm your participation 👇.",
) -> discord.Embed:
    target_time = time_local or _normalize_event_time(event.time)
    embed = discord.Embed(title="⏰ **Event**", color=color or discord.Color.brand_green())
    lead = header or f"📅 **You were invited to {event.name}!**"
    embed.add_field(
        name="",
        value=f"{lead}\n on {target_time.date().strftime('%d.%m.%y')} at 🕒{target_time.time().strftime('%H:%M')}.",
    )
    embed.set_footer(text=footer)
    return embed


async def _send_dm_safe(
    user: discord.abc.Messageable,
    *,
    embed: discord.Embed,
    view: discord.ui.View | None = None,
) -> bool:
    try:
        if view is not None:
            await user.send(embed=embed, view=view)
        else:
            await user.send(embed=embed)
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


async def event_choices(ctx: discord.AutocompleteContext) -> list[str]:
    """Supplies up to 25 future event labels owned by ctx.interaction.user in the current guild."""
    user = ctx.interaction.user
    guild_id = ctx.interaction.guild_id
    if user is None or guild_id is None:
        return []
    bot = t.cast(Bot, ctx.bot)
    event_repo = EventRepository(bot.db.session_maker, bot.logger)
    now = datetime.now(tz=SERVER_TZ)
    events = await event_repo.get_events(guild_id=guild_id)
    filtered = [
        _event_choice_label(event)
        for event in events
        if event.host == user.id and _normalize_event_time(event.time) >= now
    ]
    return filtered[:MAX_SELECT_OPTIONS]


class InviteReminderSelectModal(discord.ui.DesignerModal):
    def __init__(
        self,
        client: Bot,
        event: GuildEvent,
        guest: int,
        status: bool,
        *args: t.Any,
        event_repo: EventRepository | None = None,
        options: list[discord.SelectOption] | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.event = event
        self.guest = guest
        self.status = status

        select_options = options if options is not None else _build_reminder_options(self.event)
        self.reminder_select = discord.ui.Select(
            placeholder="Select a reminder.",
            options=select_options,
            required=False,
            max_values=max(1, len(select_options)),
        )
        self.add_item(discord.ui.Label("Select", self.reminder_select))

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user is None:
            await interaction.response.send_message("Something went wrong.", ephemeral=True)
            return

        selected_values = self.reminder_select.values or []
        reminder_seconds = [0, *(int(v) for v in selected_values if isinstance(v, str) and v.isdigit())]
        status_update = await self.event_repo.update_confirmation(
            event_id=self.event.id,
            guest=interaction.user.id,
            confirmation=self.status,
            reminders=reminder_seconds,
        )
        if status_update:
            await interaction.response.send_message(
                f"✅ Your answer **{'Accept' if self.status else 'Reject'}** was stored and the selected reminders were set.",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message("Something went wrong.", ephemeral=True)


class ParticipationView(discord.ui.View):
    def __init__(self, client: Bot, event: GuildEvent, event_repo: EventRepository | None = None) -> None:
        super().__init__(timeout=None)
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.event = event

        accept_btn: discord.ui.Button[ParticipationView] = discord.ui.Button(
            label="✅ Accept",
            style=discord.ButtonStyle.success,
            custom_id=f"ev_part:accept:{event.id}"[:MAX_CUSTOM_ID_LEN],
        )
        accept_btn.callback = self._on_accept  # type: ignore[method-assign]

        reject_btn: discord.ui.Button[ParticipationView] = discord.ui.Button(
            label="❌ Reject",
            style=discord.ButtonStyle.danger,
            custom_id=f"ev_part:reject:{event.id}"[:MAX_CUSTOM_ID_LEN],
        )
        reject_btn.callback = self._on_decline  # type: ignore[method-assign]

        self.add_item(accept_btn)
        self.add_item(reject_btn)

    async def _on_accept(self, interaction: discord.Interaction) -> None:
        await self._respond(interaction, True)

    async def _on_decline(self, interaction: discord.Interaction) -> None:
        await self._respond(interaction, False)

    async def _respond(self, interaction: discord.Interaction, status: bool) -> None:
        if interaction.user is None:
            await interaction.response.send_message("Something went wrong.", ephemeral=True)
            return

        if status:
            options = _build_reminder_options(self.event)
            if options:
                modal = InviteReminderSelectModal(
                    client=self.client,
                    event=self.event,
                    guest=interaction.user.id,
                    status=status,
                    event_repo=self.event_repo,
                    options=options,
                    title="Reminder Selection",
                )
                await interaction.response.send_modal(modal=modal)
                return

        status_update = await self.event_repo.update_confirmation(
            event_id=self.event.id,
            guest=interaction.user.id,
            confirmation=status,
            reminders=[0],
        )
        if status_update:
            await interaction.response.send_message(
                f"✅ Your answer **{'Accept' if status else 'Reject'}** was stored.",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message("Something went wrong.", ephemeral=True)


class InviteRequestView(discord.ui.View):
    def __init__(
        self,
        client: Bot,
        event: GuildEvent,
        requester: discord.User | discord.Member,
        event_repo: EventRepository | None = None,
    ) -> None:
        super().__init__(timeout=None)
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.event = event
        self.requester = requester

    async def _respond(self, interaction: discord.Interaction, status: bool) -> None:
        if interaction.user is None or interaction.user.id != self.event.host:
            await interaction.response.send_message(
                "Only the event host can respond to this invite request.",
                ephemeral=True,
            )
            return

        if not status:
            await interaction.response.send_message(
                f"❌ Invite request from {self.requester} was declined.",
                ephemeral=True,
            )
            return

        event_obj = await self.event_repo.get_event_by_id(id=self.event.id)
        if event_obj is None:
            await interaction.response.send_message(
                "Something went wrong. The event no longer exists.",
                ephemeral=True,
            )
            return

        already_invites = await self.event_repo.get_all_confirmations_for_event(event_id=event_obj.id)
        if self.requester.id not in already_invites:
            await self.event_repo.create_confirmation(
                event_id=event_obj.id,
                guest=self.requester.id,
                confirmation=None,
                reminders=[0],
            )

        embed = _build_event_invite_embed(event_obj)
        sent = await _send_dm_safe(
            self.requester,
            embed=embed,
            view=ParticipationView(self.client, event_obj, event_repo=self.event_repo),
        )
        if sent:
            await interaction.response.send_message("✅ Invitation was sent.", ephemeral=True)
        else:
            await interaction.response.send_message(
                f"Could not DM {self.requester} (direct messages may be disabled).",
                ephemeral=True,
            )

    @discord.ui.button(label="✅ Accept", style=discord.ButtonStyle.success)
    async def accept(self, button: discord.ui.Button[t.Any], interaction: discord.Interaction) -> None:
        await self._respond(interaction, True)

    @discord.ui.button(label="❌ Reject", style=discord.ButtonStyle.danger)
    async def decline(self, button: discord.ui.Button[t.Any], interaction: discord.Interaction) -> None:
        await self._respond(interaction, False)


class EventRequestInviteModal(discord.ui.DesignerModal):
    def __init__(
        self,
        ctx: discord.ApplicationContext,
        client: Bot,
        events: list[GuildEvent],
        *args: t.Any,
        event_repo: EventRepository | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.guild_id = ctx.guild.id if ctx.guild is not None else None
        self.events = events[:MAX_SELECT_OPTIONS]

        options = [_event_select_option(event) for event in self.events]
        self.event_select = discord.ui.Select(
            placeholder="Select the Event you want to attend.",
            required=True,
            options=options,
            min_values=1,
            max_values=1,
        )
        self.add_item(discord.ui.Label("Event", self.event_select))

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user is None or not self.event_select.values:
            await interaction.response.send_message("Something went wrong.", ephemeral=True)
            return

        event_id = str(self.event_select.values[0])
        guild_id = interaction.guild_id if interaction.guild_id is not None else self.guild_id
        event_obj = await self.event_repo.get_event_by_id(id=event_id, guild_id=guild_id)
        if event_obj is None:
            await interaction.response.send_message(
                "Something went wrong. The event no longer exists.",
                ephemeral=True,
            )
            return

        already_invites = await self.event_repo.get_all_confirmations_for_event(event_id=event_id)
        if event_obj.mode == InviteMode.OPEN.value or interaction.user.id in already_invites:
            await self._send_direct_invite(interaction, event_obj, already_invites)
        elif event_obj.mode == InviteMode.INVITE_ONLY.value:
            await self._send_host_approval_request(interaction, event_obj)
        else:
            await interaction.response.send_message(
                "This event is closed and does not accept invite requests.",
                ephemeral=True,
            )

    async def _send_direct_invite(
        self, interaction: discord.Interaction, event_obj: GuildEvent, already_invites: list[int]
    ) -> None:
        assert interaction.user is not None
        if interaction.user.id not in already_invites:
            await self.event_repo.create_confirmation(
                event_id=event_obj.id,
                guest=interaction.user.id,
                confirmation=None,
                reminders=[0],
            )
        embed = _build_event_invite_embed(event_obj)
        sent = await _send_dm_safe(
            interaction.user,
            embed=embed,
            view=ParticipationView(self.client, event_obj, event_repo=self.event_repo),
        )
        if sent:
            await interaction.response.send_message(f"{interaction.user} was invited to the event.", ephemeral=True)
        else:
            await interaction.response.send_message(
                f"{interaction.user} was not invited to the event, because direct messages are disabled.",
                ephemeral=True,
            )

    async def _send_host_approval_request(self, interaction: discord.Interaction, event_obj: GuildEvent) -> None:
        assert interaction.user is not None
        host = await self.client.get_or_fetch_user(event_obj.host)
        if host is None:
            await interaction.response.send_message("Could not reach the event host.", ephemeral=True)
            return

        embed = _build_event_invite_embed(
            event_obj,
            header=f"📅 **{interaction.user} wants to attend {event_obj.name}!**",
            footer="Please accept or deny 👇.",
        )
        sent = await _send_dm_safe(
            host,
            embed=embed,
            view=InviteRequestView(self.client, event_obj, interaction.user, event_repo=self.event_repo),
        )
        if sent:
            await interaction.response.send_message(f"{host} was asked if you can attend.", ephemeral=True)
        else:
            await interaction.response.send_message(
                "Could not DM the event host (their direct messages may be disabled).",
                ephemeral=True,
            )


class EventInviteModal(discord.ui.DesignerModal):
    def __init__(
        self,
        ctx: discord.ApplicationContext,
        client: Bot,
        events: list[GuildEvent],
        *args: t.Any,
        event_repo: EventRepository | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.guild_id = ctx.guild.id if ctx.guild is not None else None

        user = ctx.interaction.user
        owned_events = [event for event in events if user is not None and user.id == event.host][:MAX_SELECT_OPTIONS]
        self.events = owned_events
        options = [_event_select_option(event) for event in owned_events]

        self.event_select = discord.ui.Select(
            placeholder="Select the Event you want to invite to.",
            required=True,
            options=options,
            min_values=1,
            max_values=1,
        )
        self.invites_select = discord.ui.Select(
            select_type=discord.ComponentType.user_select,
            placeholder="Select all you want to invite.",
            required=True,
            max_values=MAX_SELECT_OPTIONS,
        )
        self.add_item(discord.ui.Label("Event", self.event_select))
        self.add_item(discord.ui.Label("Invites", self.invites_select))

    async def _invite_guests(self, event_obj: GuildEvent) -> tuple[list[str], list[str]]:
        already_invites = set(await self.event_repo.get_all_confirmations_for_event(event_id=event_obj.id))
        invited_users: list[str] = []
        failed_users: list[str] = []
        embed = _build_event_invite_embed(event_obj)

        for invite in self.invites_select.values or []:
            if not isinstance(invite, (discord.User, discord.Member)):
                continue
            if invite.id not in already_invites:
                await self.event_repo.create_confirmation(
                    event_id=event_obj.id,
                    guest=invite.id,
                    confirmation=None,
                    reminders=[0],
                )
                already_invites.add(invite.id)
            sent = await _send_dm_safe(
                invite,
                embed=embed,
                view=ParticipationView(self.client, event_obj, event_repo=self.event_repo),
            )
            if sent:
                invited_users.append(str(invite))
            else:
                failed_users.append(str(invite))
        return invited_users, failed_users

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user is None or not self.event_select.values:
            await interaction.response.send_message("Something went wrong.", ephemeral=True)
            return

        event_id = str(self.event_select.values[0])
        guild_id = interaction.guild_id if interaction.guild_id is not None else self.guild_id
        event_obj = await self.event_repo.get_event_by_id(id=event_id, guild_id=guild_id)
        if event_obj is None:
            await interaction.response.send_message(
                "Something went wrong. The event no longer exists.",
                ephemeral=True,
            )
            return
        if event_obj.host != interaction.user.id:
            await interaction.response.send_message(
                "You can only invite users to events you host.",
                ephemeral=True,
            )
            return

        invited_users, failed_users = await self._invite_guests(event_obj)
        parts: list[str] = []
        if invited_users:
            parts.append(f"✅ Invited: {', '.join(invited_users)}")
        if failed_users:
            parts.append(f"⚠️ Could not DM (DMs disabled): {', '.join(failed_users)}")
        await interaction.response.send_message("\n".join(parts) or "No users were invited.", ephemeral=True)


class EventCreateModal(discord.ui.DesignerModal):
    def __init__(
        self,
        guild: discord.Guild,
        client: Bot,
        host: discord.User | discord.Member,
        *args: t.Any,
        event_repo: EventRepository | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.guild = guild
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.host = host

        self.event_name_input = discord.ui.InputText(placeholder="e.g. Game Night", required=True)
        self.event_date_input = discord.ui.InputText(placeholder="TT.MM.JJJJ", required=True)
        self.event_time_input = discord.ui.InputText(placeholder="HH:MM", required=True)
        self.event_guests_select = discord.ui.Select(
            select_type=discord.ComponentType.user_select,
            placeholder="Select all you want to invite.",
            required=True,
            max_values=MAX_SELECT_OPTIONS,
        )
        mode_options = [discord.SelectOption(label=mode.name, value=mode.value) for mode in InviteMode]
        self.event_mode_select = discord.ui.Select(
            placeholder="Select an invite mode.",
            options=mode_options,
            required=True,
        )

        self.add_item(discord.ui.Label("The name of the event.", self.event_name_input))
        self.add_item(discord.ui.Label("Date of the event:", self.event_date_input))
        self.add_item(discord.ui.Label("Time of the event:", self.event_time_input))
        self.add_item(discord.ui.Label("Guests", self.event_guests_select))
        self.add_item(discord.ui.Label("Invite Mode", self.event_mode_select))

    async def callback(self, interaction: discord.Interaction) -> None:
        try:
            event_time_local = _parse_event_datetime(
                self.event_date_input.value or "",
                self.event_time_input.value or "",
            )
        except ValueError:
            await interaction.response.send_message(
                "Invalid date.\nPlease use: TT.MM.JJJJ and HH:MM\nExample: 10.02.2026 and 18:00\nAnd event needs to be in the future.",
                ephemeral=True,
            )
            return

        guests = [
            guest
            for guest in (self.event_guests_select.values or [])
            if isinstance(guest, (discord.User, discord.Member))
        ]
        raw_mode = str(self.event_mode_select.values[0]) if self.event_mode_select.values else InviteMode.CLOSED.value
        mode = _resolve_invite_mode(raw_mode)

        event_id = await self.event_repo.create_event(
            host=self.host.id,
            name=(self.event_name_input.value or "").strip(),
            time=event_time_local,
            invites=guests,  # type: ignore[arg-type]
            mode=mode,
            guild_id=self.guild.id,
        )
        event_obj = await self.event_repo.get_event_by_id(event_id, guild_id=self.guild.id)
        if event_obj is None:
            await interaction.response.send_message(
                "Something went wrong. The event could not be loaded after creation.",
                ephemeral=True,
            )
            return

        embed = _build_event_invite_embed(event_obj, time_local=event_time_local)
        for user in guests:
            await _send_dm_safe(
                user,
                embed=embed,
                view=ParticipationView(self.client, event_obj, event_repo=self.event_repo),
            )

        await interaction.response.send_message("✅ Event created and guests messaged!", ephemeral=True)


class EventEditModal(discord.ui.DesignerModal):
    def __init__(
        self,
        ctx: discord.ApplicationContext,
        client: Bot,
        event: GuildEvent,
        *args: t.Any,
        event_repo: EventRepository | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.event = event
        self.guild_id = ctx.guild.id if ctx.guild is not None else event.guild_id

        self.event_name_input = discord.ui.InputText(
            placeholder="e.g. Game Night",
            value=self.event.name,
            required=True,
        )
        self.event_date_input = discord.ui.InputText(
            placeholder="TT.MM.JJJJ",
            required=True,
            value=self.event.time.strftime("%d.%m.%Y"),
        )
        self.event_time_input = discord.ui.InputText(
            placeholder="HH:MM",
            required=True,
            value=self.event.time.strftime("%H:%M"),
        )
        options = [discord.SelectOption(label=mode.name, value=mode.value) for mode in InviteMode]
        mode_show = _resolve_invite_mode(event.mode)
        self.event_mode_select = discord.ui.Select(
            placeholder=f"Select an invite mode, previous selected: {mode_show}.",
            options=options,
            required=False,
        )

        self.add_item(discord.ui.Label("The name of the event.", self.event_name_input))
        self.add_item(discord.ui.Label("When will the event happen:", self.event_date_input))
        self.add_item(discord.ui.Label("When will the event happen:", self.event_time_input))
        self.add_item(discord.ui.Label("Invite Mode", self.event_mode_select))

    async def _notify_guests_of_time_change(self, updated_event: GuildEvent) -> None:
        embed = _build_event_invite_embed(
            updated_event,
            color=discord.Color.nitro_pink(),
            header=f"📅 **The date of Event {updated_event.name}!**",
            footer="Please confirm your participation again 👇.",
        )
        for user_id in updated_event.invites:
            user_obj = await self.client.get_or_fetch_user(user_id)
            if user_obj is None:
                continue
            await _send_dm_safe(
                user_obj,
                embed=embed,
                view=ParticipationView(self.client, updated_event, event_repo=self.event_repo),
            )

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user is None or interaction.user.id != self.event.host:
            await interaction.response.send_message(
                "You can only edit events you host.",
                ephemeral=True,
            )
            return

        try:
            event_time_local = _parse_event_datetime(
                self.event_date_input.value or "",
                self.event_time_input.value or "",
            )
        except ValueError:
            await interaction.response.send_message(
                "Invalid date.\nPlease use: TT.MM.JJJJ HH:MM\nExample: 10.02.2026 18:00",
                ephemeral=True,
            )
            return

        new_name_raw = (self.event_name_input.value or "").strip()
        updated_name = new_name_raw if new_name_raw != self.event.name else None
        updated_time = event_time_local if _normalize_event_time(self.event.time) != event_time_local else None
        selected_modes = self.event_mode_select.values or []
        updated_mode: str | None = None
        if selected_modes:
            resolved_mode = _resolve_invite_mode(str(selected_modes[0]))
            if resolved_mode != self.event.mode:
                updated_mode = resolved_mode

        await self.event_repo.update_event(
            id=self.event.id,
            name=updated_name,
            time=updated_time,
            mode=updated_mode,
            guild_id=self.guild_id,
        )
        updated_event = await self.event_repo.get_event_by_id(self.event.id, guild_id=self.guild_id)
        if updated_event is None:
            await interaction.response.send_message(
                "Something went wrong. The event no longer exists.",
                ephemeral=True,
            )
            return

        if updated_time is not None:
            await self._notify_guests_of_time_change(updated_event)

        await interaction.response.send_message(
            "✅ Event updated and guests messaged! (if the date changed)",
            ephemeral=True,
        )


class EventDeleteModal(discord.ui.DesignerModal):
    def __init__(
        self,
        ctx: discord.ApplicationContext,
        client: Bot,
        event: GuildEvent,
        *args: t.Any,
        event_repo: EventRepository | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.client = client
        self.event_repo = event_repo or _default_event_repo(client)
        self.event = event
        self.guild_id = ctx.guild.id if ctx.guild is not None else event.guild_id

        self.event_delete_input = discord.ui.InputText(required=True, min_length=6, max_length=6)
        self.delete_reason_input = discord.ui.InputText(required=False)

        self.add_item(discord.ui.Label("Type DELETE to cancel the event.", self.event_delete_input))
        self.add_item(discord.ui.Label("Type the reason for the cancel.", self.delete_reason_input))

    def _build_cancel_embed(self, reason: str) -> discord.Embed:
        embed = discord.Embed(title="⏰ **Event canceled**", color=discord.Color.purple())
        base = (
            f"📅 **The event {self.event.name} \n"
            f"on {self.event.time.date().strftime('%d.%m.%y')} at 🕒{self.event.time.time().strftime('%H:%M')}\n"
        )
        text = (
            f"{base}has been canceled!**"
            if not reason
            else f"{base}has been canceled for the following reason:\n{reason}!**"
        )
        embed.add_field(name="", value=text)
        return embed

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user is None or interaction.user.id != self.event.host:
            await interaction.response.send_message(
                "You can only delete events you host.",
                ephemeral=True,
            )
            return

        typed_value = self.event_delete_input.value or ""
        if typed_value != "DELETE":
            await interaction.response.send_message(
                f"❌ You mistyped DELETE.\nYou typed {typed_value}.",
                ephemeral=True,
            )
            return

        success = await self.event_repo.delete_event(self.event.id, guild_id=self.guild_id)
        if not success:
            await interaction.response.send_message("❌ Something went wrong.", ephemeral=True)
            return

        embed = self._build_cancel_embed((self.delete_reason_input.value or "").strip())
        for user_id in self.event.invites:
            user_obj = await self.client.get_or_fetch_user(user_id)
            if user_obj is not None:
                await _send_dm_safe(user_obj, embed=embed)

        await interaction.response.send_message("✅ Event deleted.", ephemeral=True)


class EventReminder(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.event_repo = EventRepository(self.client.db.session_maker, self.logger)
        self.persistent_views_added = False

    def cog_unload(self) -> None:
        if self.reminder_loop.is_running():
            self.reminder_loop.cancel()

    async def _find_owned_event(self, guild_id: int, host_id: int, raw_choice: str) -> GuildEvent | None:
        try:
            name, time_str = raw_choice.rsplit(" | ", 1)
            event_time = datetime.strptime(time_str, "%H:%M %d.%m.%Y").replace(tzinfo=SERVER_TZ)
        except ValueError:
            return None

        events = await self.event_repo.get_events(guild_id=guild_id)
        for ev in events:
            if ev.host == host_id and ev.name == name and _normalize_event_time(ev.time) == event_time:
                return ev
        return None

    @pycog.subcommand("event")
    @commands.slash_command(
        name="create",
        description="Create an event",
        contexts={discord.InteractionContextType.guild},
    )
    async def create(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None:
            await ctx.response.send_message("This command can only be used inside a server.", ephemeral=True)
            return
        modal = EventCreateModal(
            ctx.guild, self.client, ctx.author, event_repo=self.event_repo, title="Create an Event"
        )
        await ctx.response.send_modal(modal)

    @commands.Cog.listener("on_start_done")
    async def start_done(self) -> None:
        if not self.persistent_views_added:
            now = datetime.now(tz=SERVER_TZ)
            events = await self.event_repo.get_events()
            for event in events:
                if _normalize_event_time(event.time) >= now:
                    self.client.add_view(ParticipationView(client=self.client, event=event, event_repo=self.event_repo))
            self.persistent_views_added = True
            self.logger.info("Persistent views for event invites added.")
        if not self.reminder_loop.is_running():
            self.reminder_loop.start()

    @pycog.subcommand("event")
    @commands.slash_command(
        name="invite",
        description="Invite a user to an existing event",
        contexts={discord.InteractionContextType.guild},
    )
    async def invite(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None:
            await ctx.response.send_message("This command can only be used inside a server.", ephemeral=True)
            return
        events = await self.event_repo.get_events(guild_id=ctx.guild.id)
        now = datetime.now(tz=SERVER_TZ)
        filtered_events = [
            event for event in events if event.host == ctx.author.id and _normalize_event_time(event.time) > now
        ][:MAX_SELECT_OPTIONS]
        if not filtered_events:
            await ctx.respond("Sorry, you have no future events in this server.", ephemeral=True)
            return
        modal = EventInviteModal(
            ctx, self.client, filtered_events, event_repo=self.event_repo, title="Invite user to an event"
        )
        await ctx.response.send_modal(modal)

    @pycog.subcommand("event")
    @commands.slash_command(
        name="request_invite",
        description="Request an invite to an event",
        contexts={discord.InteractionContextType.guild},
    )
    async def request_invite(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None or ctx.interaction.user is None:
            await ctx.response.send_message("This command can only be used inside a server.", ephemeral=True)
            return
        events = await self.event_repo.get_events(guild_id=ctx.guild.id)
        now = datetime.now(tz=SERVER_TZ)
        filtered_events: list[GuildEvent] = []
        for event in events:
            if _normalize_event_time(event.time) <= now:
                continue
            already_invites = await self.event_repo.get_all_confirmations_for_event(event_id=event.id)
            if ctx.interaction.user.id in already_invites or event.mode != InviteMode.CLOSED.value:
                filtered_events.append(event)
            if len(filtered_events) >= MAX_SELECT_OPTIONS:
                break
        if not filtered_events:
            await ctx.respond("Sorry, there are no future events in this server.", ephemeral=True)
            return
        modal = EventRequestInviteModal(
            ctx, self.client, filtered_events, event_repo=self.event_repo, title="Request an invite to an event"
        )
        await ctx.response.send_modal(modal)

    @pycog.subcommand("event")
    @commands.slash_command(
        name="edit",
        description="Edit an event that you created",
        contexts={discord.InteractionContextType.guild},
    )
    @discord.option(
        autocomplete=event_choices,
        name="event",
        description="Select the event you want to edit.",
        required=True,
    )
    async def edit(self, ctx: discord.ApplicationContext, event: str) -> None:
        if ctx.guild is None:
            await ctx.response.send_message("This command can only be used inside a server.", ephemeral=True)
            return
        selected_event = await self._find_owned_event(ctx.guild.id, ctx.author.id, event)
        if selected_event is None:
            await ctx.interaction.response.send_message(
                "Event not found or you are not the host of this event.",
                ephemeral=True,
            )
            return
        modal = EventEditModal(
            client=self.client,
            ctx=ctx,
            event=selected_event,
            event_repo=self.event_repo,
            title=f"Edit {selected_event.name}"[:45],
        )
        await ctx.interaction.response.send_modal(modal)

    @pycog.subcommand("event")
    @commands.slash_command(
        name="delete",
        description="Delete an event that you created",
        contexts={discord.InteractionContextType.guild},
    )
    @discord.option(
        autocomplete=event_choices,
        name="event",
        description="Select the event you want to delete.",
        required=True,
    )
    async def delete(self, ctx: discord.ApplicationContext, event: str) -> None:
        if ctx.guild is None:
            await ctx.response.send_message("This command can only be used inside a server.", ephemeral=True)
            return
        selected_event = await self._find_owned_event(ctx.guild.id, ctx.author.id, event)
        if selected_event is None:
            await ctx.interaction.response.send_message(
                "Event not found or you are not the host of this event.",
                ephemeral=True,
            )
            return
        modal = EventDeleteModal(
            client=self.client,
            ctx=ctx,
            event=selected_event,
            event_repo=self.event_repo,
            title=f"Delete {selected_event.name}"[:45],
        )
        await ctx.interaction.response.send_modal(modal)

    async def _send_guest_reminder(self, event: GuildEvent, user_id: int, reminder: int) -> None:
        try:
            user = await self.client.fetch_user(user_id)
        except (discord.NotFound, discord.HTTPException):
            return

        embed = discord.Embed(title="⏰ **Event**", color=discord.Color.brand_green())
        if reminder == 0:
            embed.add_field(name="", value=f"**{event.name}** starts now!")
        else:
            embed.add_field(name="", value=f"**{event.name}** starts in {sec_to_readable(reminder)}.")

        if await _send_dm_safe(user, embed=embed):
            self.logger.info(f"Reminder for {event.id} sent ({sec_to_readable(reminder)} before event)")

    async def _process_event_reminders(self, event: GuildEvent, now: datetime) -> None:
        event_time = _normalize_event_time(event.time)
        delta = (event_time - now).total_seconds()
        should_delete = delta <= 0

        for user_id in event.invites:
            conf = await self.event_repo.get_confirmation_for_event_and_user(event_id=event.id, guest=user_id)
            if conf is None:
                continue

            due_reminders = [r for r in conf.reminders if delta <= r]
            if not due_reminders:
                continue

            remaining_reminders = [r for r in conf.reminders if delta > r]
            for reminder in due_reminders:
                await self._send_guest_reminder(event, user_id, reminder)

            if not should_delete:
                await self.event_repo.update_confirmation(
                    event_id=event.id,
                    guest=user_id,
                    reminders=remaining_reminders,
                )

        if should_delete:
            await self.event_repo.delete_event(event.id)

    @tasks.loop(seconds=30)
    async def reminder_loop(self) -> None:
        try:
            now = datetime.now(tz=SERVER_TZ)
            events = await self.event_repo.get_events()
            for event in events:
                await self._process_event_reminders(event, now)
        except Exception as exc:
            self.logger.error(f"Unhandled error in reminder_loop: {exc}")


def setup(client: Bot) -> None:
    client.add_cog(EventReminder(client))
