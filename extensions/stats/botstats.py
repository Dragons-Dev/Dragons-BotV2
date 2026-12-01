import time

import discord
from discord.ext import commands, tasks

import utils
from utils import Bot, CustomLogger

from .repository import UserStatsRepository


class TimedUser:
    def __init__(self, user: discord.Member, guild: discord.Guild) -> None:
        self.user = user
        self.guild = guild
        self.time: float = time.monotonic()

    def __repr__(self) -> str:
        elapsed = time.monotonic() - self.time
        return f"TimedUser(user={self.user}, guild={self.guild}, time={elapsed:.2f}s)"


class BotStats(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.user_stats_repo = UserStatsRepository(self.client.db.session_maker)
        self.pings: list[float] = []
        self.voice_time_cache: dict[str, dict[str, TimedUser]] = {}  # structure: {guild_id: {user_id: TimedUser}}

    def cog_unload(self) -> None:
        if self.avg_ping.is_running():
            self.avg_ping.cancel()
        if self.save_voice_to_db.is_running():
            self.save_voice_to_db.cancel()

    @staticmethod
    def _is_countable_voice_state(state: discord.VoiceState | None) -> bool:
        if state is None or state.channel is None:
            return False
        if state.self_deaf or state.deaf:
            return False
        afk_channel = state.channel.guild.afk_channel
        return afk_channel is None or state.channel.id != afk_channel.id

    def _add_or_update_user(self, user: discord.Member, guild: discord.Guild) -> None:
        """
        Adds a user to the voice_time_cache or updates their time if they already exist.
        """
        guild_key = str(guild.id)
        if guild_key not in self.voice_time_cache:
            self.voice_time_cache[guild_key] = {}
        self.voice_time_cache[guild_key][str(user.id)] = TimedUser(user, guild)

    def _get_user(self, guild_id: int, user_id: int) -> TimedUser | None:
        """
        Gets a user from the voice_time_cache.
        """
        guild_cache = self.voice_time_cache.get(str(guild_id))
        if guild_cache is None:
            return None
        return guild_cache.get(str(user_id))

    def _delete_user(self, guild_id: int, user_id: int) -> None:
        """
        Deletes a user from the voice_time_cache.
        """
        guild_key = str(guild_id)
        guild_cache = self.voice_time_cache.get(guild_key)
        if guild_cache is None:
            return
        guild_cache.pop(str(user_id), None)
        if not guild_cache:
            self.voice_time_cache.pop(guild_key, None)

    @tasks.loop(minutes=1)
    async def avg_ping(self) -> None:
        await self.client.wait_until_ready()
        if len(self.pings) >= 10:
            del self.pings[0]
        self.pings.append(self.client.latency)

    def avg_latency(self) -> float:
        """
        Returns the average latency of the bot in milliseconds.
        """
        if not self.pings:
            return 0.0
        return (sum(self.pings) / len(self.pings)) * 1000

    @commands.Cog.listener("on_application_command")
    async def on_application_command(self, cmd: discord.ApplicationContext) -> None:
        """
        Keeps track how many commands a user has used per guild.
        """
        if not cmd.guild or cmd.author.bot:
            return
        await self.user_stats_repo.update_user_stat(cmd.author, utils.StatTypeEnum.CommandsUsed, 1, cmd.guild)

    @commands.Cog.listener("on_message")
    async def on_msg(self, msg: discord.Message) -> None:
        """
        Keeps track how many messages a user has sent per guild.
        """
        if msg.author.bot or not msg.guild:
            return
        await self.user_stats_repo.update_user_stat(msg.author, utils.StatTypeEnum.MessagesSent, 1, msg.guild)

    @tasks.loop(minutes=5)
    async def save_voice_to_db(self) -> None:
        """
        Saves the voice time of all users in the voice_time_cache to the database and resets their timestamps.
        """
        await self.client.wait_until_ready()
        snapshot: list[tuple[int, int, TimedUser]] = [
            (int(guild_id), int(user_id), timed_user)
            for guild_id, users in list(self.voice_time_cache.items())
            for user_id, timed_user in list(users.items())
        ]
        for guild_id, user_id, timed_user in snapshot:
            current = self._get_user(guild_id, user_id)
            if current is not timed_user:
                continue
            now = time.monotonic()
            elapsed = int(now - timed_user.time)
            if elapsed <= 0:
                continue
            timed_user.time = now
            try:
                await self.user_stats_repo.update_user_stat(
                    user=timed_user.user,
                    stat_type=utils.StatTypeEnum.VoiceTime,
                    value=elapsed,
                    guild=timed_user.guild,
                )
            except Exception as exc:
                self.logger.error(f"Failed to save voice time for user {user_id} in guild {guild_id}: {exc}")

    async def _update_voice_seconds(self, member: discord.Member, guild: discord.Guild, update: bool = False) -> None:
        """
        Updates the voice time of a member in the database. If `update` is False, deletes the user from the cache.
        """
        timed_user = self._get_user(guild.id, member.id)
        if timed_user is None:
            return
        now = time.monotonic()
        db_time = int(now - timed_user.time)
        if update:
            timed_user.time = now
        else:
            self._delete_user(guild.id, member.id)
        if db_time <= 0:
            return
        await self.user_stats_repo.update_user_stat(
            user=member, stat_type=utils.StatTypeEnum.VoiceTime, value=db_time, guild=guild
        )

    @commands.Cog.listener("on_voice_state_update")
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        """
        Listens to voice state updates and updates the voice time of the member accordingly.
        """
        if member.bot:
            return

        was_countable = self._is_countable_voice_state(before)
        is_countable = self._is_countable_voice_state(after)
        before_guild = before.channel.guild if before.channel is not None else None
        after_guild = after.channel.guild if after.channel is not None else None

        if was_countable and is_countable:
            if before_guild is not None and after_guild is not None and before_guild.id != after_guild.id:
                await self._update_voice_seconds(member, before_guild)
                self._add_or_update_user(member, after_guild)
            return

        if was_countable and before_guild is not None:
            await self._update_voice_seconds(member, before_guild)
        elif is_countable and after_guild is not None:
            self._add_or_update_user(member, after_guild)

    @commands.Cog.listener("on_start_done")
    async def on_start_done(self) -> None:
        """
        Discovers active voice channels on startup, seeds the voice cache, and starts background tasks.
        """
        for guild in self.client.guilds:
            for channel in guild.voice_channels:
                for member in channel.members:
                    if not member.bot and self._is_countable_voice_state(member.voice):
                        self._add_or_update_user(member, guild)

        if not self.avg_ping.is_running():
            self.avg_ping.start()
        if not self.save_voice_to_db.is_running():
            self.save_voice_to_db.start()


def setup(client: Bot) -> None:
    client.add_cog(BotStats(client))
