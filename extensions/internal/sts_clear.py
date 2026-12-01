from datetime import UTC, datetime

from discord.ext import commands, tasks

from utils import Bot, CustomLogger


class STSClear(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    def cog_unload(self) -> None:
        if self.delete_expired.is_running():
            self.delete_expired.cancel()

    @tasks.loop(hours=1)
    async def delete_expired(self) -> None:
        try:
            response = await self.client.sts.get_tagesschau_rows()
            if not response:
                return
            now_utc = datetime.now(UTC)
            for row in response:
                expires: datetime = row["expires"]
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=UTC)
                if expires < now_utc:
                    await self.client.sts.delete_tagesschau_id(row["id"])
        except Exception as exc:
            self.logger.error(f"Failed to delete expired STS rows: {exc}", exc_info=True)

    @commands.Cog.listener("on_start_done")
    async def start_done(self) -> None:
        if not self.delete_expired.is_running():
            self.delete_expired.start()


def setup(client: Bot) -> None:
    client.add_cog(STSClear(client))
