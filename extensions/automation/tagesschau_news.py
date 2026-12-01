import asyncio
from datetime import UTC, datetime, timedelta
import html
from typing import Any

import aiohttp
from bs4 import BeautifulSoup
import discord
from discord.ext import commands, tasks
import feedparser

from utils import Bot, CustomLogger, WebhookType

HTTP_TIMEOUT = aiohttp.ClientTimeout(total=15)
CC_ICON_URL = (
    "https://raw.githubusercontent.com/github/explore/"
    "48db34428146b2d62f0b7079fa6c12c711e2322f/topics/creative-commons/creative-commons.png"
)
TAGESSCHAU_ICON_URL = "https://www.ard.de/static/media/appIcon.ts.b846aebc4c4b299d0fbd.jpg"


def _extract_image_url(entry: dict[str, Any]) -> str | None:
    html_content = ""
    for content_item in entry.get("content", []):
        if isinstance(content_item, dict) and "value" in content_item:
            html_content = str(content_item["value"])
            break

    if not html_content:
        return None

    soup = BeautifulSoup(html.unescape(html_content), "html.parser")
    img_tag = soup.find("img")
    if img_tag and img_tag.has_attr("src"):
        src = img_tag["src"]
        if isinstance(src, str) and src.startswith("https://"):
            return src
    return None


def parse_tagesschau_feed(entry: dict[str, Any]) -> dict[str, Any]:
    """Parses an entry from feedparser into normalized UTC-aware fields."""
    pub = entry["published_parsed"]
    upd = entry["updated_parsed"]
    published = datetime(pub[0], pub[1], pub[2], pub[3], pub[4], pub[5], tzinfo=UTC)
    updated = datetime(upd[0], upd[1], upd[2], upd[3], upd[4], upd[5], tzinfo=UTC)

    return {
        "title": entry["title_detail"]["value"],
        "summary": entry["summary_detail"]["value"],
        "link": entry["link"],
        "published": published,
        "updated": updated,
        "id": entry["id"][-36:],
        "image": _extract_image_url(entry),
    }


def _build_news_embed(ent: dict[str, Any]) -> discord.Embed:
    embed = discord.Embed(
        title=ent["title"],
        url=ent["link"],
        description=(
            f"{ent['summary']}\n\n"
            f"Published: {discord.utils.format_dt(ent['published'])}\n"
            f" Updated: {discord.utils.format_dt(ent['updated'])}"
        ),
        color=discord.Color.from_rgb(60, 87, 141),
        footer=discord.EmbedFooter(
            text="Distributed in compliance with the Creative Commons license\n(CC BY-SA)",
            icon_url=CC_ICON_URL,
        ),
        author=discord.EmbedAuthor(
            name="Source: Tagesschau.de",
            url="https://www.tagesschau.de",
            icon_url=TAGESSCHAU_ICON_URL,
        ),
    )
    image_url = ent.get("image")
    if isinstance(image_url, str) and image_url.startswith("https://"):
        embed.set_image(url=image_url)
    return embed


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class TagesschauFeed(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self.url = "https://www.tagesschau.de/infoservices/alle-meldungen-100~rss2.xml"
        self.session: aiohttp.ClientSession | None = None

    def cog_unload(self) -> None:
        if self.gather_news.is_running():
            self.gather_news.cancel()
        if self.session is not None and not self.session.closed:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.session.close())
            except RuntimeError:
                pass

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                headers={"User-Agent": f"Dragons BotV{self.client.version}"},
                timeout=HTTP_TIMEOUT,
            )
        return self.session

    async def _process_entry(self, entry: dict[str, Any]) -> discord.Embed | None:
        ent = parse_tagesschau_feed(entry)
        resp = await self.client.sts.get_tagesschau_id(ent["id"])
        expires = datetime.now(UTC) + timedelta(days=5)

        if resp is not None:
            if _normalize_utc(resp["updated"]) == ent["updated"]:
                return None
            await self.client.sts.delete_tagesschau_id(ent["id"])

        await self.client.sts.enter_tagesschau_id(uuid=ent["id"], updated=ent["updated"], expires=expires)
        embed = _build_news_embed(ent)
        if embed.title and "Liveblog" in embed.title:
            return None
        return embed

    @tasks.loop(seconds=90)
    async def gather_news(self) -> None:
        """Fetches news from tagesschau.de, parses them, and dispatches new entries."""
        await self.client.wait_until_ready()
        session = await self._ensure_session()
        try:
            async with session.get(self.url) as request:
                if request.status != 200:
                    self.logger.warning(f"Requested {self.url}; unexpected status {request.status}")
                    return
                self.logger.debug(f"Requested {self.url}; {request.status}")
                data = await request.text()
        except (aiohttp.ClientError, TimeoutError) as exc:
            self.logger.warning(f"Failed to fetch Tagesschau feed: {exc}")
            return

        news = feedparser.parse(data)
        new_entries: list[tuple[discord.Embed, WebhookType]] = []
        for entry in news.get("entries", []):
            try:
                embed = await self._process_entry(entry)
            except Exception as exc:
                self.logger.warning(f"Skipping malformed Tagesschau entry: {exc}")
                continue
            if embed is not None:
                new_entries.append((embed, WebhookType.Tagesschau))

        if new_entries:
            self.logger.debug(f"Sent {len(new_entries)} entries to `on_webhook_entry`")
            self.client.dispatch("webhook_entry", new_entries)

    @commands.Cog.listener("on_start_done")
    async def on_start_done(self) -> None:
        await self._ensure_session()
        if not self.gather_news.is_running():
            self.gather_news.start()


def setup(client: Bot) -> None:
    client.add_cog(TagesschauFeed(client))
