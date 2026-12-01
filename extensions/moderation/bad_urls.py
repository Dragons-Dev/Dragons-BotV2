import asyncio
import re
from urllib.parse import urlsplit

import aiohttp
from aiocache import SimpleMemoryCache
import discord
from discord.ext import commands

from config import GOOGLE_API_KEY
from utils import Bot, CustomLogger, InfractionsEnum

GOOGLE_API_KEY_REGEX = r"AIza[0-9A-Za-z-_]{35}"
SAFEBROWSING_TIMEOUT = aiohttp.ClientTimeout(total=10)
DEFAULT_CACHE_TTL = 3600
MAX_EMBED_DESCRIPTION_LENGTH = 4096

THREAT_TYPES = {
    0: "THREAT_TYPE_UNSPECIFIED",
    1: "MALWARE",
    2: "SOCIAL_ENGINEERING",
    3: "UNWANTED_SOFTWARE",
    4: "POTENTIALLY_HARMFUL_APPLICATION",
}


def canonicalize_url(raw_url: str) -> str:
    """Normalize a URL into a canonical scheme-less form preserving path and query string."""
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    if not re.match(r"^https?://", cleaned, re.IGNORECASE):
        cleaned = f"http://{cleaned}"
    parts = urlsplit(cleaned)
    if not parts.hostname:
        return ""
    host = parts.hostname.lower()
    if parts.port is not None:
        host = f"{host}:{parts.port}"
    path = parts.path or ""
    if path == "/":
        path = ""
    query = f"?{parts.query}" if parts.query else ""
    return f"{host}{path}{query}"


# these functions were entirely written by AI but still reviewed by human.
def read_varint(data: bytes, index: int) -> tuple[int, int]:
    """Read a protobuf varint starting at ``index`` with bounds validation."""
    value = 0
    shift = 0
    length = len(data)
    while True:
        if index >= length:
            raise ValueError("Truncated protobuf varint")
        if shift > 63:
            raise ValueError("Protobuf varint exceeds 64-bit limit")
        byte = data[index]
        index += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            break
        shift += 7
    return value, index


def _read_protobuf_field(data: bytes, index: int, wire_type: int) -> tuple[bytes | int, int]:
    """Read a single protobuf field payload for ``wire_type`` starting at ``index``."""
    length = len(data)
    if wire_type == 0:
        return read_varint(data, index)
    if wire_type == 1:
        if index + 8 > length:
            raise ValueError("Truncated 64-bit protobuf field")
        return data[index : index + 8], index + 8
    if wire_type == 2:
        field_len, index = read_varint(data, index)
        if field_len < 0 or index + field_len > length:
            raise ValueError("Truncated length-delimited protobuf field")
        return data[index : index + field_len], index + field_len
    if wire_type == 5:
        if index + 4 > length:
            raise ValueError("Truncated 32-bit protobuf field")
        return data[index : index + 4], index + 4
    raise ValueError(f"Unknown wire type {wire_type}")


def parse_protobuf(data: bytes) -> list[tuple[int, int, bytes | int]]:
    """Parse a protobuf message into a list of generic ``(field_number, wire_type, value)`` tuples."""
    index = 0
    length = len(data)
    fields: list[tuple[int, int, bytes | int]] = []
    while index < length:
        key, index = read_varint(data, index)
        wire_type = key & 0x7
        field_num = key >> 3
        value, index = _read_protobuf_field(data, index, wire_type)
        fields.append((field_num, wire_type, value))
    return fields


def _parse_threat_types(t_wire: int, t_val: bytes | int) -> list[int]:
    if t_wire == 0 and isinstance(t_val, int):
        return [t_val]
    if t_wire == 2 and isinstance(t_val, bytes):
        types: list[int] = []
        p_idx = 0
        while p_idx < len(t_val):
            p_val, p_idx = read_varint(t_val, p_idx)
            types.append(p_val)
        return types
    return []


def _parse_threat_fields(threat_fields: list[tuple[int, int, bytes | int]]) -> dict[str, object]:
    threat_url = ""
    threat_types: list[int] = []
    for t_num, t_wire, t_val in threat_fields:
        if t_num == 1 and t_wire == 2 and isinstance(t_val, bytes):
            threat_url = t_val.decode("utf-8", errors="ignore")
        elif t_num == 2:
            threat_types.extend(_parse_threat_types(t_wire, t_val))
    return {
        "url": threat_url,
        "threat_types": [THREAT_TYPES.get(t, f"UNKNOWN({t})") for t in threat_types],
    }


def _parse_duration_fields(duration_fields: list[tuple[int, int, bytes | int]]) -> int | None:
    for d_num, d_wire, d_val in duration_fields:
        if d_num == 1 and d_wire == 0 and isinstance(d_val, int):
            return d_val
    return None


def parse_search_urls_response(data: bytes) -> dict[str, object]:
    """Parse a Safe Browsing ``urls:search`` protobuf response."""
    fields = parse_protobuf(data)
    matches: list[dict[str, object]] = []
    cache_duration_sec: int | None = None

    for field_num, wire_type, value in fields:
        if field_num == 1 and wire_type == 2 and isinstance(value, bytes):
            matches.append(_parse_threat_fields(parse_protobuf(value)))
        elif field_num == 2 and wire_type == 2 and isinstance(value, bytes):
            cache_duration_sec = _parse_duration_fields(parse_protobuf(value))

    return {"matches": matches, "cache_duration_sec": cache_duration_sec}


async def _query_safebrowsing(
    session: aiohttp.ClientSession,
    urls_to_check: list[str],
    params: list[tuple[str, str]],
    cog_logger: CustomLogger,
) -> dict[str, object] | None:
    try:
        async with session.get(
            "https://safebrowsing.googleapis.com/v5/urls:search",
            params=params,
        ) as response:
            cog_logger.debug(f"Checking URLs: {urls_to_check} | API Response Status: {response.status}")
            if response.status != 200:
                return None
            body = await response.read()
            return parse_search_urls_response(body)
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        cog_logger.warning(f"Safe Browsing request/parse failed: {exc}")
        return None


async def fetch_safebrowsing(
    urls: list[str],
    cog_logger: CustomLogger,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, object] | None:
    """Query the Google Safe Browsing v5 API for up to 50 URLs."""
    if not GOOGLE_API_KEY:
        cog_logger.warning("Google API key is not configured; skipping Safe Browsing lookup.")
        return None

    urls_to_check = urls[:50]
    params: list[tuple[str, str]] = [("key", GOOGLE_API_KEY)]
    for url in urls_to_check:
        params.append(("urls", url))

    if session is not None and not session.closed:
        return await _query_safebrowsing(session, urls_to_check, params, cog_logger)

    async with aiohttp.ClientSession(timeout=SAFEBROWSING_TIMEOUT) as temp_session:
        return await _query_safebrowsing(temp_session, urls_to_check, params, cog_logger)


def _build_warning_description(content: str, filtered_urls: list[str]) -> str:
    links_block = "\n".join(f"- `{url}`" for url in filtered_urls)
    suffix = f"\n\nYou were warned due to these links.\n{links_block}"
    if len(suffix) >= MAX_EMBED_DESCRIPTION_LENGTH:
        return suffix[: MAX_EMBED_DESCRIPTION_LENGTH - 3] + "..."

    max_content_len = MAX_EMBED_DESCRIPTION_LENGTH - len(suffix)
    if len(content) > max_content_len:
        truncated = content[: max(0, max_content_len - 3)] + "..."
        return f"{truncated}{suffix}"
    return f"{content}{suffix}"


def _extract_canonical_matches(api_result: dict[str, object]) -> list[str]:
    matches = api_result.get("matches")
    if not isinstance(matches, list):
        return []
    canonical_matches: list[str] = []
    for match in matches:
        if not isinstance(match, dict):
            continue
        raw_url = match.get("url")
        if isinstance(raw_url, str):
            normalized = canonicalize_url(raw_url)
            if normalized:
                canonical_matches.append(normalized)
    return canonical_matches


class SafebrowsingCog(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.url_cache: SimpleMemoryCache = SimpleMemoryCache()
        self.reg_url = r"(?:(?:https?):\/\/)?[\w/\-?=%.]+\.[\w/\-&?=%.]+"
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=SAFEBROWSING_TIMEOUT)
        return self._session

    def cog_unload(self) -> None:
        if self._session is not None and not self._session.closed:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._session.close())
            except RuntimeError:
                pass

    def _extract_urls(self, content: str) -> set[str]:
        matches = re.finditer(self.reg_url, content, re.MULTILINE)
        canonical_urls: set[str] = set()
        for match in matches:
            normalized = canonicalize_url(match.group())
            if normalized:
                canonical_urls.add(normalized)
        return canonical_urls

    async def _check_cache(self, urls: set[str]) -> tuple[list[str], list[str]]:
        filtered_urls: list[str] = []
        urls_to_fetch: list[str] = []
        for url in urls:
            cached_result = await self.url_cache.get(url)
            if cached_result is True:
                filtered_urls.append(url)
            elif cached_result is None:
                urls_to_fetch.append(url)
        return filtered_urls, urls_to_fetch

    async def _fetch_and_cache(self, urls_to_fetch: list[str]) -> list[str] | None:
        api_result = await fetch_safebrowsing(urls_to_fetch, self.logger, session=self._get_session())
        if api_result is None:
            self.logger.warning(
                f"Failed to fetch Safe Browsing results for URLs: {urls_to_fetch} | API Result: {api_result}"
            )
            return None

        raw_ttl = api_result.get("cache_duration_sec")
        ttl = raw_ttl if isinstance(raw_ttl, int) and raw_ttl > 0 else DEFAULT_CACHE_TTL

        remaining_safe = set(urls_to_fetch)
        new_bad_urls = _extract_canonical_matches(api_result)
        for canonical_match in new_bad_urls:
            await self.url_cache.set(canonical_match, True, ttl=ttl)
            remaining_safe.discard(canonical_match)

        for url in remaining_safe:
            await self.url_cache.set(url, False, ttl=ttl)
        return new_bad_urls

    async def _filter_urls(self, urls: set[str]) -> list[str] | None:
        filtered_urls, urls_to_fetch = await self._check_cache(urls)
        if not urls_to_fetch:
            return filtered_urls

        new_bad = await self._fetch_and_cache(urls_to_fetch)
        if new_bad is None:
            return None
        filtered_urls.extend(new_bad)
        return filtered_urls

    async def _handle_message(self, msg: discord.Message) -> None:
        if msg.author.bot or not self.client.user or msg.author.id == self.client.user.id or not msg.guild:
            return

        urls = self._extract_urls(msg.content)
        if not urls:
            return

        filtered_urls = await self._filter_urls(urls)
        if not filtered_urls:
            return

        try:
            await msg.delete(reason="Detected as bad url")
        except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
            self.logger.warning(f"Failed to delete bad-URL message {msg.id}: {exc}")

        link_bed = discord.Embed(
            title="Message context",
            description=_build_warning_description(msg.content, filtered_urls),
            color=discord.Color.green(),
        )
        link_bed.set_author(name=msg.author.display_name, icon_url=msg.author.display_avatar.url)
        link_bed.set_footer(text="If you believe this is a mistake, please contact a moderator.")

        self.client.dispatch(
            "moderation_action",
            InfractionsEnum.Warn,
            msg.author,
            msg.guild,
            "Bad URL sent",
            self.client.user,
            log_reason="Sending a malicious link",
            embed_title="Message delete",
            extra_embeds=[link_bed],
            dm_info_text="You were warned due to the message above.",
        )

    @commands.Cog.listener("on_message")
    async def message_event(self, msg: discord.Message) -> None:
        await self._handle_message(msg)

    @commands.Cog.listener("on_message_edit")
    async def message_edit_event(self, before: discord.Message, after: discord.Message) -> None:
        if before.content == after.content:
            return
        await self._handle_message(after)


def setup(client: Bot) -> None:
    if not GOOGLE_API_KEY or re.match(GOOGLE_API_KEY_REGEX, GOOGLE_API_KEY) is None:
        client.logger.error("No Google API key provided, skipping bad url detection")
        return
    client.add_cog(SafebrowsingCog(client))
