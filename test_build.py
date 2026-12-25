"""Unit and integration tests for build.py (market_for and cache ticker stripping)."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build


class MarketForTests(unittest.TestCase):
    def test_us_equity_phrases_with_modifiers_classify_as_us(self):
        cases = [
            ("Cổ phiếu công nghệ Mỹ đã thực sự thoát hiểm hay chưa?", "stocks"),
            ("Cổ phiếu chip Mỹ phục hồi mạnh sau phiên bán tháo", "world"),
            ("Cổ phiếu ngân hàng Mỹ chịu sức ép trước thềm họp Fed", "business"),
            ("Cổ phiếu vốn hóa lớn của Mỹ dẫn dắt nhịp tăng", "world"),
            ("Cổ phiếu công nghệ Hoa Kỳ quay đầu giảm điểm", "stocks"),
            ("Giá dầu, chứng khoán Mỹ cùng tăng mạnh", "business"),
        ]
        for title, section in cases:
            with self.subTest(title=title, section=section):
                self.assertEqual(build.market_for(title, section), "us")

    def test_vn_export_and_tariff_titles_stay_vn(self):
        cases = [
            ("Cổ phiếu xuất khẩu sang Mỹ tăng trần", "stocks"),
            ("Thuế quan Mỹ tác động tới chứng khoán Việt Nam", "stocks"),
            ("Cổ phiếu dệt may chịu áp lực thuế Mỹ", "business"),
        ]
        for title, section in cases:
            with self.subTest(title=title, section=section):
                self.assertEqual(build.market_for(title, section), "vn")

    def test_other_markets_and_world_vn_titles_return_none(self):
        self.assertIsNone(build.market_for("Cổ phiếu Nhật Bản tăng mạnh theo Nikkei", "world"))
        self.assertIsNone(build.market_for("Chứng khoán Trung Quốc lao dốc", "stocks"))
        self.assertIsNone(build.market_for("VN-Index tăng nhẹ phiên sáng", "world"))


class CacheTickerStrippingTests(unittest.TestCase):
    def test_strip_cache_fields_removes_tickers_without_mutating(self):
        raw = {
            "url": "https://vneconomy.vn/test.htm",
            "title": "Test",
            "tickers": ["vn:FPT"],
            "summary": "Ok.",
        }
        cleaned = build.strip_cache_fields(raw)
        self.assertNotIn("tickers", cleaned)
        self.assertEqual(cleaned["summary"], "Ok.")
        self.assertEqual(raw["tickers"], ["vn:FPT"])

    def test_build_main_strips_tickers_from_previous_and_legacy_cache(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        recent = (now - timedelta(hours=2)).isoformat()
        older = (now - timedelta(hours=6)).isoformat()

        prev_article = {
            "title": "Nvidia mất gần một nửa giá trị vốn hóa thị trường",
            "url": "https://vneconomy.vn/nvidia-drop.htm",
            "publisher": "VnEconomy",
            "market": "us",
            "published_at": older,
            "summary": "Cổ phiếu Nvidia phục hồi nhẹ trong phiên gần nhất.",
            "tickers": ["us:NVDA"],
        }
        live_article = {
            "title": "Cổ phiếu công nghệ Mỹ đã thực sự thoát hiểm hay chưa?",
            "url": "https://vneconomy.vn/us-tech.htm",
            "publisher": "VnEconomy",
            "market": "us",
            "published_at": recent,
        }
        legacy_cache = {
            "https://vneconomy.vn/legacy.htm": {
                "title": "Bản tin cũ có tickers rò",
                "url": "https://vneconomy.vn/legacy.htm",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": older,
                "tickers": [],
            }
        }

        def fake_read_feed(feed):
            _, url, section = feed
            if section == "stocks":
                return url, [live_article]
            return url, []

        with TemporaryDirectory() as tmp:
            site_dir = Path(tmp) / "site"
            site_dir.mkdir()
            state_path = site_dir / "bulletin.json"
            tickers_path = site_dir / "tickers.json"
            cache_path = Path(tmp) / "summary-cache.json"

            state_path.write_text(
                json.dumps(
                    {
                        "updated_at": older,
                        "unavailable": [],
                        "articles": {"vn": [], "us": [prev_article]},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cache_path.write_text(json.dumps(legacy_cache, ensure_ascii=False), encoding="utf-8")

            with (
                patch.object(build, "SITE", site_dir),
                patch.object(build, "STATE", state_path),
                patch.object(build, "TICKERS_STATE", tickers_path),
                patch.object(build, "SUMMARY_CACHE", cache_path),
                patch.object(build, "read_feed", side_effect=fake_read_feed),
                patch.object(build, "summarize_articles"),
            ):
                build.main()

            written_cache = json.loads(cache_path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(written_cache), 2)
            for url, entry in written_cache.items():
                self.assertNotIn("tickers", entry, msg=f"tickers leaked into cache for {url}")

            written_state = json.loads(state_path.read_text(encoding="utf-8"))
            by_url = {a["url"]: a for a in written_state["articles"]["us"]}
            self.assertEqual(by_url[prev_article["url"]]["tickers"], ["us:NVDA"])
            self.assertIn(live_article["url"], by_url)
            self.assertTrue((site_dir / "index.html").exists())
            self.assertTrue(tickers_path.exists())


if __name__ == "__main__":
    unittest.main()
