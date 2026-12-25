import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from build import render_group
from summarize import SUMMARY_REVISION, summarize_articles
from tickers import TICKERS_VERSION, load_registry, tag_article, tag_articles, validate_registry


class TickerTaggingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = load_registry(Path(__file__).with_name("tickers.json"))

    def tag(self, market, title, summary=None):
        article = {"market": market, "title": title}
        if summary is not None:
            article["summary"] = summary
        return tag_article(article, self.registry)

    def test_exact_registry_counts_and_no_yeg(self):
        self.assertEqual(TICKERS_VERSION, "v2")
        vn = [item for item in self.registry if item["market"] == "vn"]
        us = [item for item in self.registry if item["market"] == "us"]
        self.assertEqual(len(vn), 10)
        self.assertEqual(len(us), 10)
        self.assertFalse(any(item["symbol"] == "YEG" for item in self.registry))
        for item in self.registry:
            self.assertTrue(item.get("verification_url", "").startswith("https://"))

    def test_validate_registry_rejects_duplicate_and_missing_fields(self):
        dup = [
            {"key": "vn:FPT", "market": "vn", "symbol": "FPT", "exchange": "HOSE", "name": "FPT"},
            {"key": "vn:FPT", "market": "vn", "symbol": "FPT", "exchange": "HOSE", "name": "FPT"},
        ]
        with self.assertRaisesRegex(ValueError, "Duplicate registry key"):
            validate_registry(dup)
        with self.assertRaisesRegex(ValueError, "missing required field"):
            validate_registry([{"key": "vn:FPT", "market": "vn", "symbol": "FPT", "exchange": "HOSE"}])
        with self.assertRaisesRegex(ValueError, "does not match market"):
            validate_registry([{"key": "vn:FPT", "market": "vn", "symbol": "FPT", "exchange": "NASDAQ", "name": "FPT"}])

    def test_positive_vn_and_us_matches(self):
        self.assertEqual(self.tag("vn", "Cổ phiếu FPT tăng mạnh dẫn dắt nhóm công nghệ"), ["vn:FPT"])
        self.assertEqual(self.tag("vn", "Tập đoàn FPT công bố doanh thu quý"), ["vn:FPT"])
        self.assertEqual(
            self.tag(
                "us",
                "Các nghị sĩ Quốc hội Mỹ đang nắm bao nhiêu cổ phiếu Nvidia?",
                "Tổng giá trị cổ phiếu Nvidia mà nhóm 9 nghị sĩ này kê khai nằm trong khoảng từ 1,5 triệu đến 7 triệu USD.",
            ),
            ["us:NVDA"],
        )
        self.assertEqual(self.tag("us", "Cổ phiếu NVDA hồi phục 3%"), ["us:NVDA"])

    def test_matches_from_verified_summary_only(self):
        self.assertEqual(
            self.tag(
                "vn",
                "Nhà đầu tư bắt đáy cổ phiếu Dược Cửu Long",
                "Thực hiện xong các lệnh giao dịch giá mở cửa, mã DCL lập tức tăng 6,9% lên mức cao nhất phiên 10.500 đồng.",
            ),
            ["vn:DCL"],
        )
        self.assertEqual(
            self.tag(
                "vn",
                "Mắc kẹt vì trung bình giá cổ phiếu",
                "Thực tế, PNJ và YEG nằm trong nhóm cổ phiếu giảm mạnh nhất năm nay.",
            ),
            ["vn:PNJ"],
        )

    def test_parallel_stock_list_context(self):
        self.assertEqual(
            self.tag("vn", "Cổ phiếu FPT và HPG cùng hút dòng tiền khối ngoại"),
            ["vn:FPT", "vn:HPG"],
        )
        self.assertEqual(
            self.tag("vn", "Cổ phiếu FPT, HPG và VCB cùng hút dòng tiền"),
            ["vn:FPT", "vn:HPG", "vn:VCB"],
        )
        self.assertEqual(
            self.tag("vn", "FPT, HPG và VCB cùng tăng mạnh"),
            ["vn:FPT", "vn:HPG", "vn:VCB"],
        )

    def test_comma_non_list_does_not_leak_context(self):
        self.assertEqual(
            self.tag("vn", "Cổ phiếu FPT tăng mạnh, HPG không liên quan"),
            ["vn:FPT"],
        )
        self.assertEqual(
            self.tag("vn", "Hội thảo công nghệ, HPG và VCB đều tham dự"),
            [],
        )

    def test_market_scoping_blocks_bare_and_allows_explicit_cross_market(self):
        self.assertEqual(self.tag("us", "Cổ phiếu FPT tăng mạnh"), [])
        self.assertEqual(self.tag("us", "Cổ phiếu $FPT tăng mạnh"), [])
        self.assertEqual(self.tag("vn", "Cổ phiếu Apple tăng mạnh"), [])
        self.assertEqual(self.tag("us", "Cổ phiếu (HOSE: FPT) tăng mạnh"), ["vn:FPT"])
        self.assertEqual(self.tag("vn", "Cổ phiếu (NASDAQ: NVDA) tăng mạnh"), ["us:NVDA"])
        self.assertEqual(self.tag("vn", "Cổ phiếu Nvidia tăng mạnh"), ["us:NVDA"])

    def test_alphabet_requires_googl_or_class_a(self):
        self.assertEqual(self.tag("us", "Cổ phiếu Alphabet tăng 2% trên sàn Nasdaq"), [])
        self.assertEqual(self.tag("us", "Alphabet báo lãi vượt dự báo"), [])
        self.assertEqual(self.tag("us", "Cổ phiếu GOOGL tăng 2%"), ["us:GOOGL"])
        self.assertEqual(self.tag("us", "Cổ phiếu Alphabet loại A tăng mạnh"), ["us:GOOGL"])

    def test_false_positives_blocked(self):
        cases = [
            ("vn", "Nhận định fpt và ssi trong ngắn hạn"),
            ("vn", "XFPT và dịch vụ FPTSoftware mở rộng"),
            ("us", "Dịch vụ service và dòng chip AMDX ra mắt"),
            ("vn", "Giá quả táo Apple nhập khẩu giảm mạnh"),
            ("us", "Rừng Amazon đối mặt mùa khô kỷ lục"),
            ("us", "Du lịch rừng Amazon, chi phí 300 USD"),
            ("us", "Thẻ meta giúp tối ưu SEO cho website"),
            ("vn", "VN-Index dự báo kiểm định đáy 1625 điểm trong tuần tới"),
            ("vn", "Sản lượng điện khí ước tính tăng gần 80% trong năm 2027, cổ phiếu nào được gọi tên?"),
        ]
        for market, title in cases:
            with self.subTest(market=market, title=title):
                self.assertEqual(self.tag(market, title), [])

    def test_wrong_exchange_prefix_blocks_bare_symbol(self):
        self.assertEqual(self.tag("vn", "Cổ phiếu NASDAQ: FPT tăng mạnh"), [])
        self.assertEqual(self.tag("us", "Cổ phiếu NYSE: NVDA tăng 2%"), [])
        self.assertEqual(self.tag("vn", "Cổ phiếu HOSE: FPT tăng mạnh"), ["vn:FPT"])
        self.assertEqual(self.tag("us", "Cổ phiếu NASDAQ: NVDA tăng mạnh"), ["us:NVDA"])

    def test_duplicate_symbol_across_markets_requires_exchange_or_name(self):
        dup_registry = validate_registry([
            {
                "key": "vn:ABC",
                "market": "vn",
                "symbol": "ABC",
                "exchange": "HOSE",
                "name": "ABC Việt Nam",
                "aliases": ["ABC Việt Nam"],
            },
            {
                "key": "us:ABC",
                "market": "us",
                "symbol": "ABC",
                "exchange": "NASDAQ",
                "name": "ABC Corp US",
                "aliases": ["ABC Corp US"],
            },
        ])
        self.assertEqual(tag_article({"market": "us", "title": "Cổ phiếu ABC tăng 2%"}, dup_registry), [])
        self.assertEqual(tag_article({"market": "us", "title": "Cổ phiếu $ABC tăng 2%"}, dup_registry), [])
        self.assertEqual(tag_article({"market": "us", "title": "Cổ phiếu (HOSE: ABC) tăng 2%"}, dup_registry), ["vn:ABC"])
        self.assertEqual(tag_article({"market": "vn", "title": "Cổ phiếu ABC Việt Nam tăng 2%"}, dup_registry), ["vn:ABC"])

    def test_missing_or_null_summary_still_tags_from_title(self):
        self.assertEqual(tag_article({"market": "vn", "title": "Cổ phiếu FPT lập đỉnh mới"}, self.registry), ["vn:FPT"])
        self.assertEqual(
            tag_article({"market": "vn", "title": "Cổ phiếu FPT lập đỉnh mới", "summary": None}, self.registry),
            ["vn:FPT"],
        )

    def test_registry_change_does_not_mutate_cache_or_load_model(self):
        now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
        article = {
            "url": "https://vneconomy.vn/test-fpt.htm",
            "title": "Cổ phiếu FPT tăng nhẹ",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": now.isoformat(),
            "summary": "Cổ phiếu FPT đóng cửa tăng 1%.",
            "summary_revision": SUMMARY_REVISION,
            "summary_checked_at": (now - timedelta(minutes=10)).isoformat(),
        }
        cache = {article["url"]: copy.deepcopy(article)}
        before_cache = copy.deepcopy(cache)

        with patch("summarize.fetch_article") as mock_fetch, patch("summarize.load_model") as mock_load:
            selected = {"vn": [copy.deepcopy(article)], "us": []}
            summarize_articles(selected, cache, now)
            tagged_1 = tag_articles(selected, self.registry)
            smaller = [entry for entry in self.registry if entry["key"] != "vn:FPT"]
            tagged_2 = tag_articles(selected, smaller)

            mock_fetch.assert_not_called()
            mock_load.assert_not_called()

        self.assertEqual(cache, before_cache)
        self.assertEqual(tagged_1["vn"][0]["tickers"], ["vn:FPT"])
        self.assertEqual(tagged_2["vn"][0]["tickers"], [])

    def test_recheck_due_fetches_source_without_loading_bartpho(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        excerpt = "VN-Index tăng 0,28% khi đóng cửa, sau khi giảm mạnh trong phiên sáng."
        saved = {
            "url": "https://vneconomy.vn/recheck.htm",
            "title": "Bản tin thị trường",
            "published_at": (now - timedelta(hours=7)).isoformat(),
            "summary": excerpt,
            "summary_revision": SUMMARY_REVISION,
            "summary_checked_at": (now - timedelta(hours=7)).isoformat(),
        }
        item = {k: saved[k] for k in ("url", "title", "published_at")}
        with patch("summarize.fetch_article", return_value=[excerpt]) as mock_fetch, patch(
            "summarize.load_model"
        ) as mock_load:
            summarize_articles({"vn": [item]}, {saved["url"]: saved}, now)
            mock_fetch.assert_called_once()
            mock_load.assert_not_called()
        self.assertEqual(item["summary"], excerpt)
        self.assertEqual(item["summary_revision"], SUMMARY_REVISION)

    def test_render_group_emits_ticker_chips_for_tagged_stories_only(self):
        registry_by_key = {entry["key"]: entry for entry in self.registry}
        articles = [
            {
                "title": "Nhà đầu tư bắt đáy cổ phiếu Dược Cửu Long",
                "url": "https://vnexpress.net/dcl-test.html",
                "publisher": "VnExpress",
                "market": "vn",
                "published_at": "2026-12-18T08:34:43+00:00",
                "summary": None,
                "tickers": ["vn:DCL"],
            },
            {
                "title": "Bản tin chung không gắn mã",
                "url": "https://vneconomy.vn/no-ticker.htm",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-18T07:00:00+00:00",
                "tickers": [],
            },
            {
                "title": "Bài cũ thiếu trường tickers",
                "url": "https://vneconomy.vn/legacy.htm",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-18T06:00:00+00:00",
            },
        ]
        html = render_group("Việt Nam", "viet-nam", articles, registry_by_key)
        self.assertIn('href="ticker.html?market=vn&amp;symbol=DCL"', html)
        self.assertIn("DCL · HOSE", html)
        self.assertEqual(html.count('class="ticker-chip"'), 1)

    def test_v2_context_fixes_enumeration_group_support_and_vic(self):
        self.assertEqual(
            self.tag(
                "vn",
                'Hơn 1,5 tỷ USD vốn ngoại chuẩn bị "bơm" vào thị trường',
                "Các cổ phiếu khác cũng có giá trị giải ngân đáng chú ý gồm VPB, MSN, VNM, VCB và FPT.",
            ),
            ["vn:FPT", "vn:VCB", "vn:VNM"],
        )
        self.assertEqual(
            self.tag(
                "vn",
                "Khối ngoại gây ấn tượng khi bất ngờ mua ròng gần 400 tỷ",
                "MBB, VPB, FPT, DMX, KLB, MWG và SSI cũng nằm trong nhóm hỗ trợ chỉ số.",
            ),
            ["vn:FPT", "vn:MWG", "vn:SSI"],
        )
        self.assertEqual(
            self.tag(
                "vn",
                "Blog chứng khoán: Nguy cơ phá đáy",
                "Ngay cả khi VIC được kéo lên phút chót cũng không thể xoay chuyển cục diện.",
            ),
            ["vn:VIC"],
        )

    def test_v2_context_negative_guards(self):
        cases = [
            ("vn", "Khách sạn VIC được kéo dài thời gian ưu đãi cuối năm"),
            ("vn", "Mã giảm giá cho khách hàng gồm VIC và FPT"),
            ("vn", "Hội thảo tài chính có VIC, FPT và VNM cùng tham gia"),
        ]
        for market, title in cases:
            with self.subTest(market=market, title=title):
                self.assertEqual(self.tag(market, title), [])


if __name__ == "__main__":
    unittest.main()
