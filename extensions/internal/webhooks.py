import discord
from discord.ext import commands, tasks
from discord.utils import get_or_fetch

from utils import Bot, CustomLogger
from utils.enums import SettingsEnum, WebhookType

TAGESSCHAU_IMAGE = "https://www.ard.de/static/media/appIcon.ts.b846aebc4c4b299d0fbd.jpg"


class InternalHooks(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.send_queue: list[tuple[discord.Embed, WebhookType]] = []
        self.webhooks: dict[int, dict[int, discord.Webhook]] = {}

    def cog_unload(self) -> None:
        if self.send_news.is_running():
            self.send_news.cancel()

    def _evict_webhook(self, guild_id: int, channel_id: int) -> None:
        guild_hooks = self.webhooks.get(guild_id)
        if guild_hooks is not None:
            guild_hooks.pop(channel_id, None)

    async def get_or_fetch_webhook(self, guild_id: int, channel_id: int) -> discord.Webhook | None:
        """
        Tries getting a webhook from the local cache. If this fails it fetches the webhooks from the Discord channel
        and saves them to the cache.
        """
        if self.client.user is None:
            return None

        cached = self.webhooks.get(guild_id, {}).get(channel_id)
        if cached is not None:
            return cached

        guild = await get_or_fetch(self.client, discord.Guild, guild_id, default=None)
        if guild is None:
            self.logger.warning(f"Guild {guild_id} not found when resolving webhook.")
            return None

        channel = await get_or_fetch(guild, discord.TextChannel, channel_id, default=None)
        if not isinstance(channel, discord.TextChannel):
            self.logger.warning(f"TextChannel {channel_id} not found in guild {guild_id}.")
            return None

        expected_name = f"{self.client.user.name} Webhook"
        hooks = await channel.webhooks()
        webhook = next(
            (
                hook
                for hook in hooks
                if hook.name == expected_name and hook.user == self.client.user and hook.token is not None
            ),
            None,
        )
        if webhook is None:
            webhook = await channel.create_webhook(name=expected_name)

        self.webhooks.setdefault(guild_id, {})[channel_id] = webhook
        return webhook

    def _drain_batch(self) -> dict[WebhookType, list[discord.Embed]]:
        sub_lists: dict[WebhookType, list[discord.Embed]] = {}
        remaining: list[tuple[discord.Embed, WebhookType]] = []
        for embed, receiver in self.send_queue:
            bucket = sub_lists.setdefault(receiver, [])
            if len(bucket) < 10:
                bucket.append(embed)
            else:
                remaining.append((embed, receiver))
        self.send_queue = remaining
        return sub_lists

    async def _send_tagesschau_to_guild(
        self,
        guild_id: int,
        channel_id: int,
        embeds: list[discord.Embed],
    ) -> None:
        try:
            webhook = await self.get_or_fetch_webhook(guild_id, channel_id)
            if webhook is None:
                return
            await webhook.send(embeds=embeds, username="Tagesschau", avatar_url=TAGESSCHAU_IMAGE)
        except discord.NotFound:
            self._evict_webhook(guild_id, channel_id)
            try:
                webhook = await self.get_or_fetch_webhook(guild_id, channel_id)
                if webhook is not None:
                    await webhook.send(embeds=embeds, username="Tagesschau", avatar_url=TAGESSCHAU_IMAGE)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as retry_exc:
                self._evict_webhook(guild_id, channel_id)
                self.logger.warning(
                    f"Failed to send Tagesschau webhook after retry for guild {guild_id} channel {channel_id}: {retry_exc}"
                )
        except (discord.Forbidden, discord.HTTPException) as exc:
            self._evict_webhook(guild_id, channel_id)
            self.logger.warning(f"Failed to send Tagesschau webhook for guild {guild_id} channel {channel_id}: {exc}")

    @tasks.loop(minutes=1)
    async def send_news(self) -> None:
        if not self.send_queue:
            return

        sub_lists = self._drain_batch()
        tagesschau_embeds = sub_lists.get(WebhookType.Tagesschau)
        if not tagesschau_embeds:
            return

        resp = await self.client.db.get_all_settings(SettingsEnum.TagesschauChannel)
        if not resp:
            return

        for setting in resp:
            await self._send_tagesschau_to_guild(setting.guild, setting.value, tagesschau_embeds)

    @commands.Cog.listener("on_webhook_entry")
    async def on_webhook_entry(self, entries: list[tuple[discord.Embed, WebhookType]]) -> None:
        self.send_queue.extend(entries)
        self.logger.debug(f"{len(entries)} messages added to queue.")
        self.logger.debug(f"{len(self.send_queue)} messages in queue.")

    @commands.Cog.listener("on_start_done")
    async def start_done(self) -> None:
        if not self.send_news.is_running():
            self.send_news.start()


def setup(client: Bot) -> None:
    client.add_cog(InternalHooks(client))
