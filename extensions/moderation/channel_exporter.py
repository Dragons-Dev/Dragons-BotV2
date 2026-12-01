import base64
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
import io
import re

import chat_exporter
import discord
import pycord.multicog as pycog
from discord.ext import commands, tasks

from utils import Bot, CustomLogger, is_team
from utils.enums import SettingsEnum

from .models import CachedAttachment
from .repository import ChannelExporterRepository

__all__ = [
    "MAX_ATTACHMENT_SIZE",
    "SAFE_MIME_TYPES",
    "ChannelExporter",
    "DatabaseAttachmentHandler",
    "export_and_archive_channel",
    "sanitize_content_type",
    "sanitize_filename",
    "setup",
]

MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024  # 10 MB
ORPHANED_ATTACHMENT_TTL_DAYS = 7

SAFE_MIME_TYPES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "video/mp4",
        "video/webm",
        "text/plain",
    }
)
_SAFE_AUDIO_MIME_RE = re.compile(r"^audio/[a-z0-9.+-]+$")
_FILENAME_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_content_type(content_type: str | None) -> str:
    """Normalizes a MIME type and restricts it to a strict allowlist to prevent data-URI XSS."""
    if not content_type:
        return "application/octet-stream"
    normalized = content_type.split(";", 1)[0].strip().lower()
    if normalized in SAFE_MIME_TYPES or _SAFE_AUDIO_MIME_RE.match(normalized):
        return normalized
    return "application/octet-stream"


def sanitize_filename(name: str, fallback: str = "export") -> str:
    """Sanitizes a filename fragment by removing path separators and unsafe characters."""
    cleaned = _FILENAME_UNSAFE_RE.sub("_", name).strip("._-")
    return cleaned[:100] if cleaned else fallback


class DatabaseAttachmentHandler(chat_exporter.AttachmentHandler):
    """Replaces Discord attachment URLs with base64 data URIs from cached attachments in the database."""

    def __init__(
        self,
        cached_attachments: Sequence[CachedAttachment] | dict[int, CachedAttachment],
    ) -> None:
        if isinstance(cached_attachments, dict):
            attachments_list = list(cached_attachments.values())
            self.cached_by_id: dict[int, CachedAttachment] = cached_attachments
        else:
            attachments_list = list(cached_attachments)
            self.cached_by_id = {att.attachment_id: att for att in cached_attachments}

        filename_counts: dict[str, int] = {}
        filename_map: dict[str, CachedAttachment] = {}
        for att in attachments_list:
            filename_counts[att.filename] = filename_counts.get(att.filename, 0) + 1
            filename_map[att.filename] = att
        self.cached_by_name: dict[str, CachedAttachment] = {
            name: att for name, att in filename_map.items() if filename_counts[name] == 1
        }

    async def process_asset(self, attachment: discord.Attachment) -> discord.Attachment:
        cached = self.cached_by_id.get(attachment.id) or self.cached_by_name.get(attachment.filename)
        if cached is not None:
            safe_mime = sanitize_content_type(cached.content_type)
            b64_str = base64.b64encode(cached.data).decode("ascii")
            data_uri = f"data:{safe_mime};base64,{b64_str}"
            attachment.url = data_uri
            attachment.proxy_url = data_uri
        return attachment


async def export_and_archive_channel(
    bot: Bot,
    channel: discord.TextChannel | discord.Thread,
    guild: discord.Guild,
    exported_by_id: int,
    exporter_repo: ChannelExporterRepository | None = None,
) -> tuple[str | None, int | None]:
    """
    Exports a channel to HTML transcript, embeds cached attachments as base64 data URIs,
    archives the HTML transcript in the database, and deletes cached attachments.

    Returns:
        tuple[str | None, int | None]: (transcript_html, archive_id) or (None, None) if transcript is empty.
    """
    if exporter_repo is None:
        exporter_repo = ChannelExporterRepository(bot.db.session_maker)

    cached_attachments = await exporter_repo.get_channel_attachments(channel.id)
    cached_map = {att.attachment_id: att for att in cached_attachments}
    handler = DatabaseAttachmentHandler(cached_map)

    transcript_html = await chat_exporter.export(
        channel=channel,
        guild=guild,
        military_time=True,
        fancy_times=True,
        bot=bot,
        support_dev=False,
        attachment_handler=handler,
    )

    if not transcript_html or transcript_html.lstrip().startswith("Whoops! Something went wrong"):
        return None, None

    channel_name = getattr(channel, "name", f"channel-{channel.id}")
    archive_id = await exporter_repo.save_transcript(
        guild_id=guild.id,
        channel_id=channel.id,
        channel_name=channel_name,
        exported_by=exported_by_id,
        html_content=transcript_html,
    )
    await exporter_repo.delete_channel_attachments(channel.id)
    return transcript_html, archive_id


class ChannelExporter(commands.Cog):
    def __init__(self, client: Bot, exporter_repo: ChannelExporterRepository | None = None) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.exporter_repo = exporter_repo or ChannelExporterRepository(self.client.db.session_maker)

    def cog_unload(self) -> None:
        if self.cleanup_orphaned_attachments.is_running():
            self.cleanup_orphaned_attachments.cancel()

    @commands.Cog.listener("on_start_done")
    async def on_start_done(self) -> None:
        if not self.cleanup_orphaned_attachments.is_running():
            self.cleanup_orphaned_attachments.start()

    @tasks.loop(hours=6)
    async def cleanup_orphaned_attachments(self) -> None:
        cutoff = datetime.now(UTC) - timedelta(days=ORPHANED_ATTACHMENT_TTL_DAYS)
        try:
            deleted = await self.exporter_repo.delete_orphaned_attachments(cutoff)
            if deleted:
                self.logger.info(f"Cleaned up {deleted} orphaned cached attachment(s).")
        except Exception as exc:
            self.logger.warning(f"Failed to clean up orphaned cached attachments: {exc}")

    async def export_and_archive_channel(
        self,
        channel: discord.TextChannel | discord.Thread,
        guild: discord.Guild,
        exported_by_id: int,
    ) -> tuple[str | None, int | None]:
        return await export_and_archive_channel(
            bot=self.client,
            channel=channel,
            guild=guild,
            exported_by_id=exported_by_id,
            exporter_repo=self.exporter_repo,
        )

    async def _is_exportable_modmail_thread(self, msg: discord.Message) -> bool:
        if not msg.guild or not hasattr(self.client, "db") or not self.client.db:
            return False

        channel = msg.channel
        is_thread = (
            isinstance(channel, discord.Thread)
            or getattr(channel, "type", None)
            in (
                discord.ChannelType.public_thread,
                discord.ChannelType.private_thread,
                discord.ChannelType.news_thread,
            )
            or getattr(channel, "parent_id", None) is not None
        )
        if not is_thread:
            return False

        setting = await self.client.db.get_setting(SettingsEnum.ModmailChannel, msg.guild)
        if setting is None:
            return False

        modmail_channel_id = int(setting.value)
        parent_id = getattr(channel, "parent_id", None)
        parent = getattr(channel, "parent", None)
        if parent_id is None and parent is not None:
            parent_id = getattr(parent, "id", None)

        if parent_id == modmail_channel_id:
            return True

        if getattr(channel, "name", "").startswith("Thread for") and (
            parent_id is None or parent_id == modmail_channel_id
        ):
            return True

        return False

    async def _cache_single_attachment(self, msg: discord.Message, attachment: discord.Attachment) -> None:
        if attachment.size is not None and attachment.size >= MAX_ATTACHMENT_SIZE:
            return

        try:
            data = await attachment.read()
        except Exception as exc:
            self.logger.warning(f"Failed to read attachment {attachment.id}: {exc}")
            return

        content_type = sanitize_content_type(getattr(attachment, "content_type", None))
        saved = await self.exporter_repo.save_attachment(
            channel_id=msg.channel.id,
            message_id=msg.id,
            attachment_id=attachment.id,
            filename=attachment.filename,
            content_type=content_type,
            data=data,
        )
        if saved is None:
            self.logger.warning(
                f"Skipped caching attachment {attachment.id} in channel {msg.channel.id}: "
                "channel attachment byte limit reached."
            )

    @commands.Cog.listener("on_message")
    async def on_message(self, msg: discord.Message) -> None:
        if not getattr(msg, "attachments", None):
            return
        if not await self._is_exportable_modmail_thread(msg):
            return

        for attachment in msg.attachments:
            await self._cache_single_attachment(msg, attachment)

    @pycog.subcommand("mod")
    @is_team()
    @discord.guild_only()
    @commands.slash_command(name="export", description="Exports a channel to a single html file to archive it.")
    async def export(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None:
            await ctx.respond("This command can only be used in a server.", ephemeral=True)
            return

        channel = ctx.channel
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await ctx.respond("This command can only be used in a text channel or thread.", ephemeral=True)
            return

        await ctx.response.defer(ephemeral=True, invisible=False)
        transcript_html, archive_id = await self.export_and_archive_channel(
            channel=channel,
            guild=ctx.guild,
            exported_by_id=ctx.author.id,
        )

        if transcript_html is None:
            await ctx.followup.send("Could not export channel. The channel may be empty.", ephemeral=True)
            return

        channel_name = getattr(channel, "name", f"channel-{channel.id}")
        author_name = getattr(ctx.author, "name", "unknown")
        safe_channel = sanitize_filename(channel_name, fallback=f"channel-{channel.id}")
        safe_author = sanitize_filename(author_name, fallback="unknown")
        filename = f"{datetime.now(UTC).strftime('%Y-%m-%d')}-{safe_channel}-{safe_author}.html"
        temp = io.BytesIO(transcript_html.encode("utf-8"))
        file = discord.File(fp=temp, filename=filename)
        try:
            await ctx.followup.send(f"{channel_name} export", file=file, ephemeral=True)
        except discord.HTTPException as exc:
            self.logger.warning(f"Failed to upload exported transcript for channel {channel.id}: {exc}")
            if exc.status == 413:
                await ctx.followup.send(
                    f"The exported transcript is too large to upload to Discord, "
                    f"but it was archived in the database (Archive ID: `{archive_id}`).",
                    ephemeral=True,
                )
            else:
                await ctx.followup.send(
                    f"Failed to upload the exported transcript (Archive ID: `{archive_id}`).",
                    ephemeral=True,
                )


def setup(client: Bot) -> None:
    client.add_cog(ChannelExporter(client))
