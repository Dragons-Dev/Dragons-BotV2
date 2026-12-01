from datetime import UTC, datetime
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

from extensions.automation.release_announcer import ReleaseAnnouncer
from extensions.automation.tagesschau_news import TagesschauFeed, _build_news_embed, parse_tagesschau_feed
from utils.enums import WebhookType
from utils.utils import VersionInfo


class _AsyncCM:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, tb):
        return False


class TestTagesschauFeed(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger_patch = patch("extensions.automation.tagesschau_news.CustomLogger")
        self.logger_patch.start()
        self.addCleanup(self.logger_patch.stop)

    def test_parse_tagesschau_feed_utc_and_image_validation(self):
        entry = {
            "published_parsed": (2026, 5, 1, 10, 30, 0, 0, 0, 0),
            "updated_parsed": (2026, 5, 1, 11, 0, 0, 0, 0, 0),
            "title_detail": {"value": "Breaking News"},
            "summary_detail": {"value": "Summary text"},
            "link": "https://www.tagesschau.de/news-1",
            "id": "urn:uuid:12345678-1234-1234-1234-1234567890ab",
            "content": [{"value": '<img src="https://images.tagesschau.de/image/test.jpg" />'}],
        }
        parsed = parse_tagesschau_feed(entry)
        self.assertEqual(parsed["published"], datetime(2026, 5, 1, 10, 30, 0, tzinfo=UTC))
        self.assertEqual(parsed["updated"], datetime(2026, 5, 1, 11, 0, 0, tzinfo=UTC))
        self.assertEqual(parsed["image"], "https://images.tagesschau.de/image/test.jpg")

        entry["content"] = [{"value": '<img src="http://insecure.example/x.jpg" />'}]
        parsed_no_img = parse_tagesschau_feed(entry)
        self.assertIsNone(parsed_no_img["image"])
        embed = _build_news_embed(parsed_no_img)
        self.assertIsNone(embed.image)

    async def test_gather_news_handles_non_200_and_skips_malformed_and_liveblog(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.version = VersionInfo(3, 2, 0, "")
        bot.wait_until_ready = AsyncMock()
        bot.sts.get_tagesschau_id = AsyncMock(return_value=None)
        bot.sts.enter_tagesschau_id = AsyncMock()
        bot.dispatch = MagicMock()

        cog = TagesschauFeed(bot)

        bad_resp = MagicMock(status=503)
        session = MagicMock()
        session.closed = False
        session.get.return_value = _AsyncCM(bad_resp)
        cog.session = session

        await cog.gather_news.coro(cog)
        bot.dispatch.assert_not_called()

        ok_resp = MagicMock(status=200)
        ok_resp.text = AsyncMock(return_value="<rss/>")
        session.get.return_value = _AsyncCM(ok_resp)

        feed_data = {
            "entries": [
                {"broken": True},
                {
                    "published_parsed": (2026, 5, 1, 10, 0, 0, 0, 0, 0),
                    "updated_parsed": (2026, 5, 1, 10, 0, 0, 0, 0, 0),
                    "title_detail": {"value": "Liveblog: Updates"},
                    "summary_detail": {"value": "Live"},
                    "link": "https://www.tagesschau.de/live",
                    "id": "urn:uuid:aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                },
                {
                    "published_parsed": (2026, 5, 1, 12, 0, 0, 0, 0, 0),
                    "updated_parsed": (2026, 5, 1, 12, 0, 0, 0, 0, 0),
                    "title_detail": {"value": "Valid Headline"},
                    "summary_detail": {"value": "Details"},
                    "link": "https://www.tagesschau.de/valid",
                    "id": "urn:uuid:bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                },
            ]
        }

        with patch("extensions.automation.tagesschau_news.feedparser.parse", return_value=feed_data):
            await cog.gather_news.coro(cog)

        bot.dispatch.assert_called_once()
        event_name, payload = bot.dispatch.call_args.args
        self.assertEqual(event_name, "webhook_entry")
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0][0].title, "Valid Headline")
        self.assertEqual(payload[0][1], WebhookType.Tagesschau)

    async def test_tagesschau_start_guard_and_unload_closes_session(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.version = VersionInfo(3, 2, 0, "")
        cog = TagesschauFeed(bot)

        session = MagicMock()
        session.closed = False
        session.close = AsyncMock()
        cog.session = session

        with (
            patch.object(cog.gather_news, "is_running", return_value=True),
            patch.object(cog.gather_news, "start") as mock_start,
            patch.object(cog.gather_news, "cancel") as mock_cancel,
        ):
            await cog.on_start_done()
            mock_start.assert_not_called()

            cog.cog_unload()
            mock_cancel.assert_called_once()


class TestReleaseAnnouncer(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger_patch = patch("extensions.automation.release_announcer.CustomLogger")
        self.logger_patch.start()
        self.addCleanup(self.logger_patch.stop)

    async def test_reminder_loop_notifies_owner_on_newer_release(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.version = VersionInfo(3, 2, 0, "")
        owner = MagicMock()
        owner.send = AsyncMock()
        app_info = MagicMock()
        app_info.owner = owner
        bot.application_info = AsyncMock(return_value=app_info)

        cog = ReleaseAnnouncer(bot)

        mock_resp = MagicMock(status=200)
        mock_resp.json = AsyncMock(return_value={"tag_name": "v3.3.0"})
        mock_session = MagicMock()
        mock_session.get.return_value = _AsyncCM(mock_resp)

        with patch(
            "extensions.automation.release_announcer.aiohttp.ClientSession", return_value=_AsyncCM(mock_session)
        ):
            await cog.reminder_loop.coro(cog)

        owner.send.assert_awaited_once()

    async def test_reminder_loop_handles_http_error_and_non_200_gracefully(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        bot.version = VersionInfo(3, 2, 0, "")
        bot.application_info = AsyncMock()

        cog = ReleaseAnnouncer(bot)

        mock_resp = MagicMock(status=500)
        mock_session = MagicMock()
        mock_session.get.return_value = _AsyncCM(mock_resp)
        with patch(
            "extensions.automation.release_announcer.aiohttp.ClientSession", return_value=_AsyncCM(mock_session)
        ):
            await cog.reminder_loop.coro(cog)
        bot.application_info.assert_not_called()

        mock_session.get.side_effect = aiohttp.ClientError("network down")
        with patch(
            "extensions.automation.release_announcer.aiohttp.ClientSession", return_value=_AsyncCM(mock_session)
        ):
            await cog.reminder_loop.coro(cog)
        bot.application_info.assert_not_called()

    async def test_start_guard_and_unload(self):
        bot = MagicMock()
        bot.boot_time = MagicMock()
        cog = ReleaseAnnouncer(bot)

        with (
            patch.object(cog.reminder_loop, "is_running", return_value=True),
            patch.object(cog.reminder_loop, "start") as mock_start,
            patch.object(cog.reminder_loop, "cancel") as mock_cancel,
        ):
            await cog.start_done()
            mock_start.assert_not_called()

            cog.cog_unload()
            mock_cancel.assert_called_once()
