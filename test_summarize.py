import sys
import types
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import MagicMock, patch

from summarize import (
    FETCH_HEADERS,
    SUMMARY_REVISION,
    article_paragraphs,
    fetch_article,
    source_match,
    summarize_articles,
)


class SourceMatchTests(unittest.TestCase):
    source = "VN-Index tăng 0,28% khi đóng cửa, sau khi giảm mạnh trong phiên sáng."

    def check(self, prediction):
        return source_match("Bản tin nguồn", prediction, [self.source])

    def test_exact_sentence(self):
        self.assertEqual(self.check(self.source), self.source)

    def test_same_number_wrong_index(self):
        self.assertIsNone(self.check(self.source.replace("VN-Index", "VN30-Index")))

    def test_same_number_wrong_direction(self):
        self.assertIsNone(self.check(self.source.replace("tăng 0,28%", "giảm 0,28%")))

    def test_extra_unverified_numeric_claim_blocks_entire_candidate(self):
        for suffix in (" Nasdaq tăng 9% trong phiên.", " Nasdaq tăng hai phần trăm.", " Nasdaq tăng 9%"):
            with self.subTest(suffix=suffix):
                self.assertIsNone(self.check(self.source + suffix))

    def test_anaphoric_numbers_are_not_publishable_as_standalone(self):
        ambiguous = "Chỉ số này giảm 2% khi đóng cửa phiên giao dịch."
        self.assertIsNone(source_match("Bản tin nguồn", ambiguous, [ambiguous]))

    def test_canonical_index_numbers_do_not_mask_other_claims(self):
        evidence = "S&P 500 chốt phiên giảm 1,38% sau biến động ở nhóm công nghệ."
        self.assertEqual(source_match("Bản tin nguồn", evidence, [evidence]), evidence)
        self.assertIsNone(source_match("Bản tin nguồn", evidence.replace("1,38", "1,83"), [evidence]))


class IncrementalSummaryTests(unittest.TestCase):
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    article = {
        "url": "https://vneconomy.vn/news.htm",
        "title": "Thị trường chứng khoán",
        "published_at": now.isoformat(),
    }
    excerpt = SourceMatchTests.source

    @patch("summarize.fetch_article")
    @patch("summarize.load_model")
    def test_reuses_saved_summary_including_after_rss_reordering(self, load, fetch):
        saved = dict(self.article, summary=self.excerpt, summary_revision=SUMMARY_REVISION,
                     summary_checked_at=self.now.isoformat())
        item = dict(self.article)
        summarize_articles({"vn": [item]}, {item["url"]: saved}, self.now + timedelta(minutes=10))
        self.assertEqual(item["summary"], self.excerpt)
        fetch.assert_not_called()
        load.assert_not_called()

    @patch("summarize.load_model")
    @patch("summarize.fetch_article", return_value=["VN-Index tăng 0,18% trong phiên giao dịch."])
    def test_removed_excerpt_falls_back_without_running_bartpho_again(self, fetch, load):
        saved = dict(self.article, summary=self.excerpt, summary_revision=SUMMARY_REVISION)
        summarize_articles({"vn": [saved]}, {saved["url"]: saved}, self.now)
        self.assertIsNone(saved["summary"])
        self.assertEqual(saved["summary_revision"], SUMMARY_REVISION)
        fetch.assert_called_once()
        load.assert_not_called()

    @patch("summarize.fetch_article", return_value=None)
    @patch("summarize.load_model")
    @patch.dict("os.environ", {"HF_TOKEN": "dummy", "BARTPHO_BUNDLE_KEY": "dummy"})
    def test_unreachable_new_article_retries_later_without_loading_model(self, load, fetch):
        item = dict(self.article)
        summarize_articles({"vn": [item]}, {}, self.now)
        summarize_articles({"vn": [item]}, {item["url"]: item}, self.now + timedelta(minutes=10))
        fetch.assert_called_once()
        load.assert_not_called()

    def test_article_paragraphs_sends_user_agent_header(self):
        html = (
            '<html><head><meta property="og:description" content="Tóm tắt mở đầu."></head>'
            '<body><article class="fck_detail">'
            '<p class="Normal">Đoạn nội dung thứ nhất đủ dài để kiểm tra.</p>'
            '<p class="Normal">Đoạn nội dung thứ hai đủ dài để kiểm tra.</p>'
            "</article></body></html>"
        ).encode("utf-8")
        mock_response = MagicMock()
        mock_response.__enter__.return_value = mock_response
        mock_response.url = "https://vnexpress.net/test-article-123.html"
        mock_response.iter_content.return_value = [html]
        mock_response.raise_for_status.return_value = None

        fake_get = MagicMock(return_value=mock_response)
        fake_requests = types.SimpleNamespace(get=fake_get)
        fake_doc = MagicMock()
        fake_doc.select_one.side_effect = (
            lambda selector: {"content": "Tóm tắt mở đầu."}
            if selector == 'meta[property="og:description"]'
            else None
        )
        fake_doc.select.side_effect = (
            lambda selector: [
                types.SimpleNamespace(get_text=lambda *_a, **_kw: "Đoạn nội dung thứ nhất đủ dài để kiểm tra."),
                types.SimpleNamespace(get_text=lambda *_a, **_kw: "Đoạn nội dung thứ hai đủ dài để kiểm tra."),
            ]
            if selector == "article.fck_detail p.Normal"
            else []
        )

        def fake_soup(markup, parser):
            self.assertEqual(markup, html)
            self.assertEqual(parser, "html.parser")
            return fake_doc

        fake_bs4 = types.SimpleNamespace(BeautifulSoup=fake_soup)

        with patch.dict(sys.modules, {"requests": fake_requests, "bs4": fake_bs4}):
            paragraphs = article_paragraphs("https://vnexpress.net/test-article-123.html")

        self.assertEqual(
            paragraphs,
            [
                "Tóm tắt mở đầu.",
                "Đoạn nội dung thứ nhất đủ dài để kiểm tra.",
                "Đoạn nội dung thứ hai đủ dài để kiểm tra.",
            ],
        )
        fake_get.assert_called_once_with(
            "https://vnexpress.net/test-article-123.html",
            headers=FETCH_HEADERS,
            timeout=(5, 8),
            stream=True,
        )
        self.assertTrue(FETCH_HEADERS["User-Agent"])

    def test_fetch_article_logs_http_status_and_error_details_for_vnexpress(self):
        article = {
            "url": "https://vnexpress.net/test-403.html",
            "publisher": "VnExpress",
        }
        err = OSError("403 Client Error: Forbidden")
        err.response = MagicMock(status_code=403)

        buf = StringIO()
        with patch("summarize.article_paragraphs", side_effect=err), redirect_stdout(buf):
            result = fetch_article(article)
        self.assertIsNone(result)
        log = buf.getvalue()
        self.assertIn("VnExpress", log)
        self.assertIn("OSError", log)
        self.assertIn("status=403", log)
        self.assertIn(article["url"], log)

        buf2 = StringIO()
        with patch(
            "summarize.article_paragraphs", side_effect=ValueError("Article body unavailable")
        ), redirect_stdout(buf2):
            result2 = fetch_article(article)
        self.assertIsNone(result2)
        log2 = buf2.getvalue()
        self.assertIn("VnExpress", log2)
        self.assertIn("ValueError", log2)
        self.assertIn("Article body unavailable", log2)
        self.assertIn(article["url"], log2)

    def test_fetch_article_reraises_import_error_after_logging(self):
        article = {
            "url": "https://vnexpress.net/test-import.html",
            "publisher": "VnExpress",
        }
        buf = StringIO()
        with patch(
            "summarize.article_paragraphs", side_effect=ImportError("No module named 'bs4'")
        ), redirect_stdout(buf):
            with self.assertRaises(ImportError):
                fetch_article(article)
        log = buf.getvalue()
        self.assertIn("VnExpress", log)
        self.assertIn("ImportError", log)
        self.assertIn("No module named 'bs4'", log)

    @patch("summarize.load_model")
    @patch.dict("os.environ", {"HF_TOKEN": "dummy", "BARTPHO_BUNDLE_KEY": "dummy"})
    def test_import_error_during_recheck_preserves_verified_summaries(self, load):
        checked_at = (self.now - timedelta(hours=7)).isoformat()
        saved = dict(
            self.article,
            publisher="VnEconomy",
            summary=self.excerpt,
            summary_revision=SUMMARY_REVISION,
            summary_checked_at=checked_at,
        )
        retained_item = {
            "url": saved["url"],
            "title": saved["title"],
            "publisher": saved["publisher"],
            "published_at": saved["published_at"],
        }
        fresh_item = {
            "url": "https://vnexpress.net/fresh-news.html",
            "title": "Tin mới VnExpress",
            "publisher": "VnExpress",
            "published_at": self.now.isoformat(),
        }
        buf = StringIO()
        with patch(
            "summarize.article_paragraphs", side_effect=ImportError("No module named 'requests'")
        ), redirect_stdout(buf):
            summarize_articles(
                {"vn": [retained_item, fresh_item]},
                {saved["url"]: saved},
                self.now,
            )

        self.assertEqual(retained_item["summary"], self.excerpt)
        self.assertEqual(retained_item["summary_revision"], SUMMARY_REVISION)
        self.assertEqual(retained_item["summary_checked_at"], checked_at)
        self.assertNotIn("summary_to_recheck", retained_item)
        self.assertNotIn("summary_retry_at", fresh_item)
        self.assertIn("skipping 6h recheck", buf.getvalue())
        load.assert_not_called()

    @patch("summarize.load_model")
    @patch.dict("os.environ", {"HF_TOKEN": "dummy", "BARTPHO_BUNDLE_KEY": "dummy"})
    def test_import_error_on_pending_articles_skips_retry_backoff_and_model(self, load):
        fresh_item = {
            "url": "https://vnexpress.net/fresh-only.html",
            "title": "Tin mới VnExpress",
            "publisher": "VnExpress",
            "published_at": self.now.isoformat(),
        }
        buf = StringIO()
        with patch(
            "summarize.article_paragraphs", side_effect=ImportError("No module named 'bs4'")
        ), redirect_stdout(buf):
            summarize_articles({"vn": [fresh_item]}, {}, self.now)

        self.assertNotIn("summary_retry_at", fresh_item)
        self.assertNotIn("summary", fresh_item)
        self.assertIn("Source reader unavailable", buf.getvalue())
        load.assert_not_called()
