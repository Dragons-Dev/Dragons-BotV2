from logging import CRITICAL, DEBUG, ERROR, INFO, WARNING
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

LOG_LEVEL_PARSER = {
    "debug": DEBUG,
    "info": INFO,
    "warning": WARNING,
    "error": ERROR,
    "critical": CRITICAL,
}


def _load_server_tz(tz_name: str | None) -> ZoneInfo:
    candidate = (tz_name or "").strip() or "UTC"
    try:
        return ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


load_dotenv(dotenv_path=".env")

DISCORD_API_KEY = os.getenv("DISCORD_API_KEY", "")
# The token you get from discord for authorizing your bot. https://discord.com/developers/applications

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///data/content.sqlite")
# The database you want to utilize. Check out https://www.sqlalchemy.org/ for more information

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
# An API key from Google Cloud (Safe Browsing API), required in order to scan for harmful URLs.
# https://console.cloud.google.com/apis/library/safebrowsing.googleapis.com

DEBUG_GUILDS: list[int] = []
# A debug guild. this is an optional value. this increases the time in which the commands show up after updating, but it
# will lead to commands not showing up in dm's which disables some features

log_level = LOG_LEVEL_PARSER.get(os.getenv("log_level", "INFO").lower(), INFO)
# the log level. this bot has built in logging. by modifying this value with one from the first import you change what's
# logged
discord_log_level = LOG_LEVEL_PARSER.get(os.getenv("discord_log_level", "INFO").lower(), WARNING)
# the log level for discord. Lowering this may lead to huge logs.

IPC_SECRET = os.getenv("IPC_SECRET", "")
# this secret will be used to encrypt the communication between the bot and webinterface

SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID", "")
SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "")
# get from https://developer.spotify.com/dashboard/

SERVER_TZ = _load_server_tz(os.getenv("SERVER_TZ", "UTC"))
