from datetime import time

import aiohttp
import discord
from discord.ext import commands, tasks

from config import SERVER_TZ
from utils import Bot, CustomLogger, VersionInfo

HTTP_TIMEOUT = aiohttp.ClientTimeout(total=15)


class ReleaseAnnouncer(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.repo = "Dragons-Dev/Dragons-BotV2"
        self.github_api = f"https://api.github.com/repos/{self.repo}"

    def cog_unload(self) -> None:
        if self.reminder_loop.is_running():
            self.reminder_loop.cancel()

    @commands.Cog.listener("on_start_done")
    async def start_done(self) -> None:
        if not self.reminder_loop.is_running():
            self.reminder_loop.start()

    async def _fetch_latest_version(self) -> VersionInfo | None:
        async with (
            aiohttp.ClientSession(timeout=HTTP_TIMEOUT) as session,
            session.get(f"{self.github_api}/releases/latest") as response,
        ):
            if response.status != 200:
                self.logger.warning(f"GitHub releases API returned status {response.status}")
                return None
            payload = await response.json()

        tag_name = payload.get("tag_name") if isinstance(payload, dict) else None
        if not isinstance(tag_name, str) or not tag_name:
            self.logger.warning("GitHub releases API payload missing valid tag_name")
            return None

        github_version = VersionInfo.from_str(tag_name)
        if github_version.mayor == -1 or github_version.minor == -1 or github_version.patch == -1:
            return None
        return github_version

    async def _notify_owner(self, github_version: VersionInfo) -> None:
        owner = (await self.client.application_info()).owner
        if owner is None:
            self.logger.critical("Owner is None; cannot send update notification.")
            return
        em = discord.Embed(title="🚨 UPDATE YOUR BOT", color=discord.Color.brand_red())
        em.add_field(
            name="Version",
            value=(
                f"Your bot is no longer on the newest version `{github_version}`.\n"
                f"Your bot is on version `{self.client.version}`."
            ),
        )
        await owner.send(embed=em)

    @tasks.loop(time=time(hour=12, tzinfo=SERVER_TZ))
    async def reminder_loop(self) -> None:
        try:
            github_version = await self._fetch_latest_version()
            if github_version is None or self.client.version >= github_version:
                return
            self.logger.info(f"Newer release on GitHub. Please update. Version: {github_version}")
            await self._notify_owner(github_version)
        except (aiohttp.ClientError, TimeoutError, ValueError, discord.Forbidden, discord.HTTPException) as exc:
            self.logger.warning(f"Release check failed: {exc}")
        except Exception as exc:
            self.logger.error(f"Unexpected error in release announcer: {exc}", exc_info=True)


def setup(client: Bot) -> None:
    client.add_cog(ReleaseAnnouncer(client))
