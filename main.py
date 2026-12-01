import json
import logging
import os
from pathlib import Path
import time
from datetime import UTC, datetime as dt
from sys import exit as exit_
from sys import stdout

import aiohttp
import discord
from discord.ext import commands

import config
from config import DISCORD_API_KEY
from utils import NON_EXTENSION_FILES, Bot, VersionInfo
from utils.logger import CustomFormatter

DISABLED_JSON_PATH = Path("./assets/disabled.json")

bot = Bot(
    command_prefix=commands.when_mentioned,
    case_insensitive=True,
    strip_after_prefix=True,
    intents=discord.Intents.all(),
    activity=discord.CustomActivity(name="Booting...", state="Booting..."),
    status=discord.Status.dnd,
    version=VersionInfo(3, 0, 1, ""),
)


async def _log_gateway_session_limit() -> None:
    timeout = aiohttp.ClientTimeout(total=10)
    headers = {"Authorization": f"Bot {DISCORD_API_KEY}", "User-Agent": f"Dragons BotV{bot.version}"}
    try:
        async with aiohttp.ClientSession("https://discord.com", headers=headers, timeout=timeout) as session:
            async with session.get("/api/v10/gateway/bot") as resp:
                bot.logger.debug(f"Requested {resp.url}; Received {resp.status}")
                if not resp.ok:
                    bot.logger.warning(f"Failed to fetch gateway session limit: HTTP {resp.status}")
                    return
                data = await resp.json()
    except (aiohttp.ClientError, TimeoutError) as exc:
        bot.logger.warning(f"Error fetching gateway session limit: {exc}")
        return

    limit_info = data.get("session_start_limit")
    if not isinstance(limit_info, dict):
        return
    remaining = limit_info.get("remaining")
    reset_after = limit_info.get("reset_after", 0)
    reset_ts = dt.fromtimestamp(time.time() + (int(reset_after) / 1000), tz=UTC).strftime("%d.%m.%Y %H:%M:%S UTC")
    bot.logger.info(f"Session start limit {remaining} | Resets at {reset_ts}")


@bot.listen("on_ready", once=True)
async def on_boot() -> None:
    await bot.setup_databases()
    await bot.ensure_application_emoji("dragon_scale", "assets/dragon_scale.png")
    await _log_gateway_session_limit()

    elapsed = (dt.now(UTC) - bot.boot_time).seconds
    bot.logger.info(f"Bot started at {bot.boot_time.strftime('%H:%M:%S')} UTC | Boot took ~{elapsed}s")
    if bot.user is not None:
        bot.logger.info(
            f"Name: {bot.user.name}#{bot.user.discriminator} | ID: {bot.user.id} | "
            f"Latency: {round(bot.latency * 1000)}ms | Version: {bot.version}"
        )
    bot.logger.info(f"It's on {len(bot.guilds)} servers")
    bot.dispatch("start_done")


def _load_extension_store(path: Path) -> tuple[dict[str, bool], bool]:
    if not path.is_file():
        return {}, True
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): bool(v) for k, v in data.items()}, False
    except (OSError, json.JSONDecodeError) as exc:
        bot.logger.warning(f"Failed to load {path}, recreating defaults: {exc}")
    return {}, True


def _save_extension_store(path: Path, store: dict[str, bool]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(store, f, indent=4)
        f.write("\n")


def _discover_extension_names(root_dir: str = "./extensions") -> list[str]:
    ext_names: list[str] = []
    for root, _dirs, files in os.walk(root_dir):
        for file in files:
            if file.endswith(".py") and not file.startswith("_") and file not in NON_EXTENSION_FILES:
                rel_path = os.path.relpath(os.path.join(root, file), ".")
                ext_names.append(rel_path.replace(os.sep, ".").removesuffix(".py"))
    return ext_names


def _load_single_extension(ext_name: str, enabled: bool) -> None:
    if not enabled:
        bot.logger.warning(f"{ext_name} is disabled!")
        return
    try:
        bot.load_extension(ext_name)
        bot.logger.info(f"{ext_name} loaded successfully!")
    except Exception as exc:
        bot.logger.critical(f"{ext_name}: {exc}", exc_info=True)
        exit_("Error loading extensions!")


def _load_extensions(store_path: Path = DISABLED_JSON_PATH) -> None:
    extension_store, dirty = _load_extension_store(store_path)

    for ext_name in _discover_extension_names():
        if ext_name not in extension_store:
            extension_store[ext_name] = True
            dirty = True
        _load_single_extension(ext_name, extension_store[ext_name])

    if dirty:
        _save_extension_store(store_path, extension_store)


if __name__ == "__main__":
    dc_logger = logging.getLogger("discord")
    dc_logger.setLevel(config.discord_log_level)
    console_handle = logging.StreamHandler(stdout)
    console_handle.setFormatter(CustomFormatter())
    console_handle.setLevel(config.discord_log_level)
    dc_logger.addHandler(console_handle)
    sqlalchemy_logger = logging.getLogger("sqlalchemy.engine")
    sqlalchemy_logger.setLevel(logging.WARNING)
    sqlalchemy_logger.addHandler(console_handle)

    _load_extensions()

    if DISCORD_API_KEY == "":
        bot.logger.critical("No token has been passed to the bot.")
        exit_(1)

    try:
        bot.run(DISCORD_API_KEY)
    except KeyboardInterrupt:
        bot.logger.critical("Shutting down...")
