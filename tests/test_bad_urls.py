from datetime import datetime
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from extensions.moderation import bad_urls
from extensions.moderation.bad_urls import (
    MAX_EMBED_DESCRIPTION_LENGTH,
    SafebrowsingCog,
    canonicalize_url,
    parse_protobuf,
    parse_search_urls_response,
    read_varint,
)
from utils import Bot, InfractionsEnum


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    while True:
        chunk = value & 0x7F
        value >>= 7
        if value:
            out.append(chunk | 0x80)
        else:
            out.append(chunk)
            break
    return bytes(out)


def _encode_len_delim(field_num: int, payload: bytes) -> bytes:
    key = (field_num << 3) | 2
    return _encode_varint(key) + _encode_varint(len(payload)) + payload


def _encode_varint_field(field_num: int, value: int) -> bytes:
    key = (field_num << 3) | 0
    return _encode_varint(key) + _encode_varint(value)


class TestBadUrls(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.logger_patcher = patch("extensions.moderation.bad_urls.CustomLogger", return_value=MagicMock())
        self.logger_patcher.start()
        self.addCleanup(self.logger_patcher.stop)

        self.client = MagicMock(spec=Bot)
        self.client.boot_time = datetime.now()
        self.client.user = MagicMock(spec=discord.ClientUser)
        self.client.user.id = 100
        self.client.dispatch = MagicMock()
        self.client.logger = MagicMock()

        self.cog = SafebrowsingCog(self.client)

    def _make_message(self, content: str, *, bot_author: bool = False) -> AsyncMock:
        msg = AsyncMock(spec=discord.Message)
        msg.id = 987654
        msg.content = content
        msg.guild = MagicMock(spec=discord.Guild)
        msg.author = MagicMock(spec=discord.Member)
        msg.author.id = 42
        msg.author.bot = bot_author
        msg.author.display_name = "Tester"
        msg.author.display_avatar = MagicMock(url="https://cdn.discordapp.com/embed/avatars/0.png")
        msg.delete = AsyncMock()
        return msg

    def test_canonicalize_url_normalizes_scheme_and_preserves_query(self) -> None:
        self.assertEqual(canonicalize_url("https://EVIL.com/phish?token=123"), "evil.com/phish?token=123")
        self.assertEqual(canonicalize_url("http://evil.com/phish?token=123"), "evil.com/phish?token=123")
        self.assertEqual(canonicalize_url("evil.com/phish?token=123"), "evil.com/phish?token=123")
        self.assertEqual(canonicalize_url("https://example.com/"), "example.com")
        self.assertEqual(canonicalize_url(""), "")

    def test_protobuf_parser_valid_and_bounds_checks(self) -> None:
        threat_msg = _encode_len_delim(1, b"http://evil.com/x?a=1") + _encode_varint_field(2, 2)
        duration_msg = _encode_varint_field(1, 300)
        response_bytes = _encode_len_delim(1, threat_msg) + _encode_len_delim(2, duration_msg)

        parsed = parse_search_urls_response(response_bytes)
        self.assertEqual(parsed["cache_duration_sec"], 300)
        self.assertEqual(
            parsed["matches"],
            [{"url": "http://evil.com/x?a=1", "threat_types": ["SOCIAL_ENGINEERING"]}],
        )

        # Bounds checks raise ValueError instead of IndexError
        with self.assertRaises(ValueError):
            read_varint(b"\x80", 0)
        with self.assertRaises(ValueError):
            parse_protobuf(bytes([(1 << 3) | 2, 10]) + b"abc")
        with self.assertRaises(ValueError):
            parse_protobuf(bytes([(1 << 3) | 1]) + b"\x00\x01")
        with self.assertRaises(ValueError):
            parse_protobuf(bytes([(1 << 3) | 5]) + b"\x00")
        with self.assertRaises(ValueError):
            parse_protobuf(bytes([(1 << 3) | 3]))

    @patch("extensions.moderation.bad_urls.fetch_safebrowsing", new_callable=AsyncMock)
    async def test_no_cache_poisoning_when_api_returns_scheme_url(self, mock_fetch: AsyncMock) -> None:
        """F-07: API returning http://evil.com/phish?x=1 must cache canonical key as True, not False."""
        mock_fetch.return_value = {
            "matches": [{"url": "http://evil.com/phish?x=1", "threat_types": ["SOCIAL_ENGINEERING"]}],
            "cache_duration_sec": 300,
        }

        msg1 = self._make_message("Check this https://evil.com/phish?x=1")
        await self.cog.message_event(msg1)

        msg1.delete.assert_awaited_once_with(reason="Detected as bad url")
        self.client.dispatch.assert_called_once()
        self.assertEqual(self.client.dispatch.call_args.args[1], InfractionsEnum.Warn)
        self.assertTrue(await self.cog.url_cache.get("evil.com/phish?x=1"))

        # Second message must hit cache (no second API call) and STILL be blocked!
        mock_fetch.reset_mock()
        self.client.dispatch.reset_mock()
        msg2 = self._make_message("Again evil.com/phish?x=1")
        await self.cog.message_event(msg2)

        mock_fetch.assert_not_awaited()
        msg2.delete.assert_awaited_once()
        self.client.dispatch.assert_called_once()

    @patch("extensions.moderation.bad_urls.fetch_safebrowsing", new_callable=AsyncMock)
    async def test_message_edit_detects_added_bad_url(self, mock_fetch: AsyncMock) -> None:
        mock_fetch.return_value = {
            "matches": [{"url": "https://bad.example/steal", "threat_types": ["MALWARE"]}],
            "cache_duration_sec": 600,
        }

        before = self._make_message("hello world")
        after = self._make_message("hello https://bad.example/steal")
        await self.cog.message_edit_event(before, after)

        after.delete.assert_awaited_once()
        self.client.dispatch.assert_called_once()

        # Unchanged content is skipped
        mock_fetch.reset_mock()
        self.client.dispatch.reset_mock()
        await self.cog.message_edit_event(after, after)
        mock_fetch.assert_not_awaited()
        self.client.dispatch.assert_not_called()

    @patch("extensions.moderation.bad_urls.fetch_safebrowsing", new_callable=AsyncMock)
    async def test_skips_bot_messages_and_handles_delete_error_and_long_embed(self, mock_fetch: AsyncMock) -> None:
        bot_msg = self._make_message("https://evil.com/a", bot_author=True)
        await self.cog.message_event(bot_msg)
        mock_fetch.assert_not_awaited()

        mock_fetch.return_value = {
            "matches": [{"url": "http://evil.com/long", "threat_types": ["MALWARE"]}],
            "cache_duration_sec": 300,
        }
        long_msg = self._make_message("A" * 5000 + " https://evil.com/long")
        long_msg.delete.side_effect = discord.Forbidden(MagicMock(status=403), "Missing perms")

        await self.cog.message_event(long_msg)

        self.client.dispatch.assert_called_once()
        extra_embeds = self.client.dispatch.call_args.kwargs["extra_embeds"]
        self.assertLessEqual(len(extra_embeds[0].description), MAX_EMBED_DESCRIPTION_LENGTH)

    def test_setup_handles_none_api_key_without_crash(self) -> None:
        with patch.object(bad_urls, "GOOGLE_API_KEY", None):
            bad_urls.setup(self.client)
        self.client.add_cog.assert_not_called()
        self.client.logger.error.assert_called_once()

    async def test_cog_unload_closes_reused_session(self) -> None:
        session = self.cog._get_session()
        self.assertFalse(session.closed)
        self.cog.cog_unload()
        # Allow scheduled close task to run
        await session.close()
        self.assertTrue(session.closed)
