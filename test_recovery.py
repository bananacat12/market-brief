"""Automated Recovery Drills (#1-#6) and ops.py telemetry verification tests."""

from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import build
import ops
import summarize


STATIC_ASSETS = {
    "app.js": b"// static sentinel app.js\nconsole.log('lkg-app');\n",
    "styles.css": b"/* static sentinel styles.css */\nbody { color: #111; }\n",
    "ticker.html": b"<!doctype html><html><body>ticker-lkg</body></html>\n",
    "legal-search.js": b"// static sentinel legal-search.js\n",
    "legal-index.json": b'{"schema":"lkg-legal-sentinel","chunks":[]}\n',
}
VNEXPRESS_RSS = "https://vnexpress.net/rss/kinh-doanh.rss"
VNECONOMY_STOCKS_RSS = "https://vneconomy.vn/chung-khoan.rss"
VNECONOMY_WORLD_RSS = "https://vneconomy.vn/kinh-te-the-gioi.rss"
VERIFIED_EXCERPT = "VN-Index tăng 0,28% khi đóng cửa, sau khi giảm mạnh trong phiên sáng."


def _rss_xml(items):
    parts = ['<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>Feed</title>']
    for item in items:
        pub = format_datetime(datetime.fromisoformat(item["published_at"]))
        parts.append(
            "<item>"
            f"<title>{item['title']}</title>"
            f"<link>{item['url']}</link>"
            f"<pubDate>{pub}</pubDate>"
            "</item>"
        )
    parts.append("</channel></rss>")
    return "".join(parts).encode("utf-8")


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _find_tmp_files(root: Path) -> list[str]:
    return [
        path.relative_to(root).as_posix()
        for path in root.rglob("*.tmp")
        if path.is_file()
    ]


class _FakeHttpResponse(BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def _setup_lkg_workspace(root: Path, now: datetime, prior_vn_articles=None, prior_us_articles=None, cache_entries=None):
    site_dir = root / "site"
    site_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in STATIC_ASSETS.items():
        (site_dir / name).write_bytes(payload)

    vn_articles = prior_vn_articles if prior_vn_articles is not None else [
        {
            "title": "VN-Index hồi phục nhẹ cuối phiên",
            "url": "https://vnexpress.net/vn-index-hoi-phuc-5159001.html",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": (now - timedelta(days=2)).isoformat(),
            "summary": VERIFIED_EXCERPT,
            "tickers": [],
        }
    ]
    us_articles = prior_us_articles if prior_us_articles is not None else [
        {
            "title": "Cổ phiếu Nvidia tăng mạnh sau phiên điều chỉnh",
            "url": "https://vneconomy.vn/co-phieu-nvidia-tang-manh.htm",
            "publisher": "VnEconomy",
            "market": "us",
            "published_at": (now - timedelta(days=1)).isoformat(),
            "summary": "Cổ phiếu Nvidia tăng 2,5% khi đóng cửa phiên giao dịch ngày thứ Năm.",
            "tickers": ["us:NVDA"],
        }
    ]
    state = {
        "updated_at": (now - timedelta(hours=1)).isoformat(),
        "unavailable": [],
        "articles": {"vn": vn_articles, "us": us_articles},
    }
    state_path = site_dir / "bulletin.json"
    tickers_path = site_dir / "tickers.json"
    health_path = site_dir / "health.json"
    index_path = site_dir / "index.html"
    cache_path = root / "summary-cache.json"

    index_path.write_text("<!doctype html><html><body>lkg-index</body></html>\n", encoding="utf-8")
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tickers_path.write_text(json.dumps([{"key": "us:NVDA", "market": "us", "symbol": "NVDA", "exchange": "NASDAQ", "name": "Nvidia"}], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    prior_health = ops.update_health_document(
        None,
        {
            "started_at": (now - timedelta(hours=1, minutes=1)).isoformat(),
            "finished_at": (now - timedelta(hours=1)).isoformat(),
            "status": "healthy",
            "degraded_reasons": [],
            "duration_sec": {"rss": 0.5, "summarize": 1.0, "render": 0.1, "total": 1.6},
        },
    )
    health_path.write_text(json.dumps(prior_health, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    cache = cache_entries if cache_entries is not None else {
        art["url"]: {
            "title": art["title"],
            "url": art["url"],
            "publisher": art["publisher"],
            "market": art["market"],
            "published_at": art["published_at"],
            "summary": art.get("summary"),
            "summary_revision": summarize.SUMMARY_REVISION,
            "summary_checked_at": (now - timedelta(hours=7)).isoformat(),
        }
        for art in (*vn_articles, *us_articles)
    }
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return site_dir, state_path, tickers_path, health_path, cache_path


class RecoveryDrillsTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def _patch_build_paths(self, site_dir, state_path, tickers_path, health_path, cache_path):
        return (
            patch.object(build, "SITE", site_dir),
            patch.object(build, "STATE", state_path),
            patch.object(build, "TICKERS_STATE", tickers_path),
            patch.object(build, "HEALTH_STATE", health_path),
            patch.object(build, "SUMMARY_CACHE", cache_path),
        )

    def test_drill_1_all_feeds_down_preserves_lkg_byte_for_byte(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_dir, state_path, tickers_path, health_path, cache_path = _setup_lkg_workspace(root, self.now)
            before = _snapshot_tree(root)

            p1, p2, p3, p4, p5 = self._patch_build_paths(site_dir, state_path, tickers_path, health_path, cache_path)
            with p1, p2, p3, p4, p5, patch.object(build, "urlopen", side_effect=OSError("DNS failure")), redirect_stdout(StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    build.main()

            self.assertIn("All feeds unavailable", str(ctx.exception))
            self.assertEqual(_snapshot_tree(root), before)
            self.assertEqual(_find_tmp_files(root), [])

    def test_drill_2_single_source_down_publishes_degraded_and_records_failed_url(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_dir, state_path, tickers_path, health_path, cache_path = _setup_lkg_workspace(root, self.now)
            fresh_vn_article = {
                "title": "VN-Index tăng điểm nhờ nhóm ngân hàng",
                "url": "https://vneconomy.vn/vn-index-tang-nho-ngan-hang.htm",
                "published_at": (self.now - timedelta(hours=2)).isoformat(),
            }

            world_item = {
                "title": "Kinh tế thế giới tăng trưởng ổn định",
                "url": "https://vneconomy.vn/kinh-te-the-gioi-on-dinh.htm",
                "published_at": (self.now - timedelta(hours=3)).isoformat(),
            }

            def fake_urlopen(request, timeout=15):
                url = request.full_url
                if url == VNEXPRESS_RSS:
                    raise OSError("503 Service Unavailable")
                if url == VNECONOMY_STOCKS_RSS:
                    return _FakeHttpResponse(_rss_xml([fresh_vn_article]))
                if url == VNECONOMY_WORLD_RSS:
                    return _FakeHttpResponse(_rss_xml([world_item]))
                raise AssertionError(f"Unexpected URL: {url}")

            p1, p2, p3, p4, p5 = self._patch_build_paths(site_dir, state_path, tickers_path, health_path, cache_path)
            with (
                p1, p2, p3, p4, p5,
                patch.object(build, "urlopen", side_effect=fake_urlopen),
                patch.object(build, "summarize_articles", return_value=summarize._new_summarize_stats()),
                redirect_stdout(StringIO()),
            ):
                build.main()

            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["unavailable"], [VNEXPRESS_RSS])
            vn_urls = {a["url"] for a in state["articles"]["vn"]}
            # Old valid <7d VnExpress article is retained alongside the fresh VnEconomy article
            self.assertIn("https://vnexpress.net/vn-index-hoi-phuc-5159001.html", vn_urls)
            self.assertIn(fresh_vn_article["url"], vn_urls)

            health = json.loads(health_path.read_text(encoding="utf-8"))
            self.assertTrue(health["survivorship_bias_warning"])
            self.assertIn("MUST NOT", health["note"])
            latest = health["latest"]
            self.assertEqual(latest["status"], "degraded")
            self.assertIn("rss_feeds_unavailable:1/3", latest["degraded_reasons"])
            self.assertEqual(latest["unavailable_feeds"], [VNEXPRESS_RSS])
            feed_by_url = {f["url"]: f for f in latest["rss_feeds"]}
            self.assertFalse(feed_by_url[VNEXPRESS_RSS]["ok"])
            self.assertIn("OSError", feed_by_url[VNEXPRESS_RSS]["error"])
            self.assertTrue(feed_by_url[VNECONOMY_STOCKS_RSS]["ok"])
            for name, payload in STATIC_ASSETS.items():
                self.assertEqual((site_dir / name).read_bytes(), payload)

    def test_drill_3_recheck_distinguishes_network_flake_from_content_changed_and_404(self):
        base_article = {
            "url": "https://vnexpress.net/recheck-case.html",
            "title": "VN-Index biến động mạnh phiên chiều",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": (self.now - timedelta(days=1)).isoformat(),
        }
        old_checked = (self.now - timedelta(hours=7)).isoformat()

        # 3a. Timeout within 24h grace period preserves verified summary
        prior = {
            base_article["url"]: {
                **base_article,
                "summary": VERIFIED_EXCERPT,
                "summary_revision": summarize.SUMMARY_REVISION,
                "summary_checked_at": old_checked,
            }
        }
        item_timeout = dict(base_article)
        with patch("summarize.article_paragraphs", side_effect=TimeoutError("read timed out")), redirect_stdout(StringIO()):
            stats_timeout = summarize.summarize_articles({"vn": [item_timeout]}, prior, self.now)

        self.assertEqual(item_timeout["summary"], VERIFIED_EXCERPT)
        self.assertEqual(item_timeout["summary_recheck_error_since"], self.now.isoformat())
        self.assertNotIn("summary_to_recheck", item_timeout)
        self.assertEqual(stats_timeout["recheck_transient_preserved"], 1)
        self.assertEqual(stats_timeout["publisher_fetch_errors"]["VnExpress"]["timeout"], 1)

        # 3b. HTTP 503 within grace period preserves verified summary
        err_503 = OSError("503 Server Error")
        err_503.response = MagicMock(status_code=503)
        item_503 = dict(base_article)
        with patch("summarize.article_paragraphs", side_effect=err_503), redirect_stdout(StringIO()):
            stats_503 = summarize.summarize_articles({"vn": [item_503]}, prior, self.now)
        self.assertEqual(item_503["summary"], VERIFIED_EXCERPT)
        self.assertEqual(stats_503["recheck_transient_preserved"], 1)
        self.assertEqual(stats_503["publisher_fetch_errors"]["VnExpress"]["http_5xx"], 1)

        # 3c. Transient failure past 24h grace period expires and clears live summary
        expired_prior = {
            base_article["url"]: {
                **prior[base_article["url"]],
                "summary_recheck_error_since": (self.now - timedelta(hours=25)).isoformat(),
            }
        }
        item_expired = dict(base_article)
        with patch("summarize.article_paragraphs", side_effect=TimeoutError("still down")), redirect_stdout(StringIO()):
            stats_expired = summarize.summarize_articles({"vn": [item_expired]}, expired_prior, self.now)
        self.assertIsNone(item_expired["summary"])
        self.assertEqual(item_expired["summary_to_recheck"], VERIFIED_EXCERPT)
        self.assertNotIn("summary_recheck_error_since", item_expired)
        self.assertEqual(stats_expired["recheck_transient_expired"], 1)

        # 3d. HTTP 404 immediately clears summary without grace period or summary_to_recheck
        err_404 = OSError("404 Client Error: Not Found")
        err_404.response = MagicMock(status_code=404)
        item_404 = dict(base_article)
        with patch("summarize.article_paragraphs", side_effect=err_404), redirect_stdout(StringIO()):
            stats_404 = summarize.summarize_articles({"vn": [item_404]}, prior, self.now)
        self.assertIsNone(item_404["summary"])
        self.assertNotIn("summary_to_recheck", item_404)
        self.assertEqual(stats_404["recheck_permanent_failed"], 1)
        self.assertEqual(stats_404["publisher_fetch_errors"]["VnExpress"]["http_4xx"], 1)

        # 3e. Content changed (fetched HTML no longer contains verified sentence) immediately clears summary
        item_changed = dict(base_article)
        with patch("summarize.article_paragraphs", return_value=["VN-Index giảm 1,2% khi đóng cửa phiên chiều."]), redirect_stdout(StringIO()):
            stats_changed = summarize.summarize_articles({"vn": [item_changed]}, prior, self.now)
        self.assertIsNone(item_changed["summary"])
        self.assertNotIn("summary_to_recheck", item_changed)
        self.assertEqual(stats_changed["recheck_content_changed"], 1)
        self.assertIn(base_article["url"], stats_changed["gate_rejected_urls"])

    def test_drill_4_missing_credentials_and_generate_runtime_error(self):
        # 4a. Missing HF_TOKEN / BARTPHO_BUNDLE_KEY
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_dir, state_path, tickers_path, health_path, cache_path = _setup_lkg_workspace(root, self.now)
            # Keep checked_at recent so recheck is skipped
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            for entry in cache.values():
                entry["summary_checked_at"] = (self.now - timedelta(hours=1)).isoformat()
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

            fresh = {
                "title": "VN-Index bật tăng đầu phiên sáng",
                "url": "https://vneconomy.vn/vn-index-bat-tang.htm",
                "published_at": (self.now - timedelta(minutes=30)).isoformat(),
            }

            def fake_urlopen(request, timeout=15):
                if request.full_url == VNECONOMY_STOCKS_RSS:
                    return _FakeHttpResponse(_rss_xml([fresh]))
                return _FakeHttpResponse(_rss_xml([]))

            clean_env = {k: v for k, v in os.environ.items() if k not in ("HF_TOKEN", "BARTPHO_BUNDLE_KEY")}
            p1, p2, p3, p4, p5 = self._patch_build_paths(site_dir, state_path, tickers_path, health_path, cache_path)
            with (
                p1, p2, p3, p4, p5,
                patch.dict(os.environ, clean_env, clear=True),
                patch.object(build, "urlopen", side_effect=fake_urlopen),
                redirect_stdout(StringIO()),
            ):
                build.main()

            state = json.loads(state_path.read_text(encoding="utf-8"))
            by_url = {a["url"]: a for group in state["articles"].values() for a in group}
            self.assertIn(fresh["url"], by_url)
            self.assertNotIn("summary", by_url[fresh["url"]])
            self.assertEqual(by_url["https://vnexpress.net/vn-index-hoi-phuc-5159001.html"]["summary"], VERIFIED_EXCERPT)

            health = json.loads(health_path.read_text(encoding="utf-8"))
            latest = health["latest"]
            self.assertEqual(latest["status"], "degraded")
            self.assertIn("credentials_unavailable", latest["degraded_reasons"])
            self.assertEqual(latest["nlp"]["fallback"]["buckets"]["runtime_error"], 1)

        # 4b. generate() raises RuntimeError -> new article stays headline-only, old summary intact, revision NOT poisoned
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_dir, state_path, tickers_path, health_path, cache_path = _setup_lkg_workspace(root, self.now)
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            for entry in cache.values():
                entry["summary_checked_at"] = (self.now - timedelta(hours=1)).isoformat()
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

            fresh = {
                "title": "VN-Index giữ vững mốc hỗ trợ",
                "url": "https://vneconomy.vn/vn-index-giu-vung-ho-tro.htm",
                "published_at": (self.now - timedelta(minutes=20)).isoformat(),
            }

            def fake_urlopen(request, timeout=15):
                if request.full_url == VNECONOMY_STOCKS_RSS:
                    return _FakeHttpResponse(_rss_xml([fresh]))
                return _FakeHttpResponse(_rss_xml([]))

            p1, p2, p3, p4, p5 = self._patch_build_paths(site_dir, state_path, tickers_path, health_path, cache_path)
            with (
                p1, p2, p3, p4, p5,
                patch.dict(os.environ, {"HF_TOKEN": "dummy", "BARTPHO_BUNDLE_KEY": "dummy"}),
                patch.object(build, "urlopen", side_effect=fake_urlopen),
                patch("summarize.article_paragraphs", return_value=["Đoạn một.", "Đoạn hai."]),
                patch("summarize.unpack_adapter"),
                patch("summarize.load_model", return_value=(MagicMock(), MagicMock(), MagicMock())),
                patch("summarize.generate", side_effect=RuntimeError("OOM killed")),
                redirect_stdout(StringIO()),
            ):
                build.main()

            written_cache = json.loads(cache_path.read_text(encoding="utf-8"))
            self.assertNotIn("summary_revision", written_cache[fresh["url"]])
            self.assertEqual(written_cache["https://vnexpress.net/vn-index-hoi-phuc-5159001.html"]["summary"], VERIFIED_EXCERPT)

            health = json.loads(health_path.read_text(encoding="utf-8"))
            latest = health["latest"]
            self.assertEqual(latest["status"], "degraded")
            self.assertIn("inference_runtime_error", latest["degraded_reasons"])
            self.assertEqual(latest["nlp"]["fallback"]["buckets"]["runtime_error"], 1)

    def test_drill_5_corrupt_output_blocked_by_validation_gate(self):
        # 5a. Placeholder {{...}} in HTML blocks replacement and preserves all static assets + summary-cache.json
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_dir, state_path, tickers_path, health_path, cache_path = _setup_lkg_workspace(root, self.now)
            before = _snapshot_tree(root)

            fresh = {
                "title": "VN-Index tăng điểm phiên mới",
                "url": "https://vneconomy.vn/vn-index-phien-moi.htm",
                "published_at": (self.now - timedelta(minutes=10)).isoformat(),
            }

            def fake_urlopen(request, timeout=15):
                if request.full_url == VNECONOMY_STOCKS_RSS:
                    return _FakeHttpResponse(_rss_xml([fresh]))
                return _FakeHttpResponse(_rss_xml([]))

            p1, p2, p3, p4, p5 = self._patch_build_paths(site_dir, state_path, tickers_path, health_path, cache_path)
            with (
                p1, p2, p3, p4, p5,
                patch.object(build, "urlopen", side_effect=fake_urlopen),
                patch.object(build, "summarize_articles", return_value=summarize._new_summarize_stats()),
                patch.object(build, "render_html", return_value="<!doctype html><html><body>{{UNREPLACED}}</body></html>"),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    build.main()

            self.assertIn("Validation gate failed", str(ctx.exception))
            self.assertIn("unreplaced placeholder", str(ctx.exception))
            self.assertEqual(_snapshot_tree(root), before)
            self.assertEqual(_find_tmp_files(root), [])

        # 5b. Direct validator checks for corrupt JSON, empty HTML, 0 valid articles, and dangling event URL
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            html_empty = d / "empty.html"
            html_empty.write_text("   ", encoding="utf-8")
            bad_bulletin = d / "bad-bulletin.json"
            bad_bulletin.write_text("{corrupt json", encoding="utf-8")
            zero_bulletin = d / "zero-bulletin.json"
            zero_bulletin.write_text(
                json.dumps({"updated_at": self.now.isoformat(), "unavailable": [], "articles": {"vn": [], "us": []}}),
                encoding="utf-8",
            )
            bad_tickers = d / "bad-tickers.json"
            bad_tickers.write_text("[]", encoding="utf-8")
            bad_health = d / "bad-health.json"
            bad_health.write_text("{}", encoding="utf-8")

            errors = build.validate_build_outputs({
                "index.html": html_empty,
                "bulletin.json": bad_bulletin,
                "tickers.json": bad_tickers,
                "health.json": bad_health,
            })
            self.assertTrue(any("empty content" in e for e in errors))
            self.assertTrue(any("invalid JSON" in e for e in errors))
            self.assertTrue(any("non-empty list" in e for e in errors))
            self.assertTrue(any("health.json" in e for e in errors))

            zero_errors = build._validate_bulletin_file(zero_bulletin)
            self.assertTrue(any("0 valid articles" in e for e in zero_errors))

            dangling_event = d / "dangling-event.json"
            dangling_event.write_text(
                json.dumps({
                    "updated_at": self.now.isoformat(),
                    "unavailable": [],
                    "articles": {
                        "vn": [{
                            "title": "Test",
                            "url": "https://vneconomy.vn/a.htm",
                            "publisher": "VnEconomy",
                            "market": "vn",
                            "published_at": self.now.isoformat(),
                        }],
                        "us": [],
                    },
                    "events": [{"event_id": "e1", "article_urls": ["https://vneconomy.vn/missing.htm"]}],
                }),
                encoding="utf-8",
            )
            dangling_errors = build._validate_bulletin_file(dangling_event)
            self.assertTrue(any("unknown url" in e for e in dangling_errors))

    def test_drill_6_source_reader_import_error_preserves_verified_summaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_dir, state_path, tickers_path, health_path, cache_path = _setup_lkg_workspace(root, self.now)
            fresh = {
                "title": "VN-Index giữ sắc xanh phiên sáng",
                "url": "https://vneconomy.vn/vn-index-giu-sac-xanh.htm",
                "published_at": (self.now - timedelta(minutes=15)).isoformat(),
            }

            def fake_urlopen(request, timeout=15):
                if request.full_url == VNECONOMY_STOCKS_RSS:
                    return _FakeHttpResponse(_rss_xml([fresh]))
                return _FakeHttpResponse(_rss_xml([]))

            p1, p2, p3, p4, p5 = self._patch_build_paths(site_dir, state_path, tickers_path, health_path, cache_path)
            with (
                p1, p2, p3, p4, p5,
                patch.dict(os.environ, {"HF_TOKEN": "dummy", "BARTPHO_BUNDLE_KEY": "dummy"}),
                patch.object(build, "urlopen", side_effect=fake_urlopen),
                patch("summarize.article_paragraphs", side_effect=ImportError("No module named 'bs4'")),
                redirect_stdout(StringIO()),
            ):
                build.main()

            state = json.loads(state_path.read_text(encoding="utf-8"))
            by_url = {a["url"]: a for group in state["articles"].values() for a in group}
            self.assertEqual(by_url["https://vnexpress.net/vn-index-hoi-phuc-5159001.html"]["summary"], VERIFIED_EXCERPT)
            self.assertIn(fresh["url"], by_url)
            self.assertNotIn("summary", by_url[fresh["url"]])

            written_cache = json.loads(cache_path.read_text(encoding="utf-8"))
            self.assertEqual(written_cache["https://vnexpress.net/vn-index-hoi-phuc-5159001.html"]["summary"], VERIFIED_EXCERPT)
            self.assertNotIn("summary_to_recheck", written_cache["https://vnexpress.net/vn-index-hoi-phuc-5159001.html"])
            self.assertNotIn("summary_retry_at", written_cache[fresh["url"]])

            health = json.loads(health_path.read_text(encoding="utf-8"))
            latest = health["latest"]
            self.assertEqual(latest["status"], "degraded")
            self.assertIn("reader_unavailable", latest["degraded_reasons"])
            self.assertTrue(latest["nlp"]["reader_unavailable"])
            self.assertEqual(latest["nlp"]["fallback"]["buckets"]["fetch_error"], 1)


class OpsTelemetryTests(unittest.TestCase):
    def test_health_rolling_window_prunes_old_and_caps_336(self):
        anchor = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
        old_run = {
            "started_at": (anchor - timedelta(days=20)).isoformat(),
            "finished_at": (anchor - timedelta(days=20)).isoformat(),
            "status": "healthy",
        }
        many_runs = [old_run]
        for idx in range(340):
            stamp = anchor - timedelta(minutes=30 * (340 - idx))
            many_runs.append({
                "started_at": stamp.isoformat(),
                "finished_at": stamp.isoformat(),
                "status": "healthy",
            })
        latest_run = {
            "started_at": anchor.isoformat(),
            "finished_at": anchor.isoformat(),
            "status": "degraded",
        }
        doc = ops.update_health_document({"runs": many_runs}, latest_run)
        self.assertEqual(len(doc["runs"]), 336)
        self.assertEqual(doc["latest"], latest_run)
        self.assertEqual(doc["runs"][-1], latest_run)
        self.assertNotIn(old_run, doc["runs"])
        self.assertTrue(doc["survivorship_bias_warning"])

    def test_github_step_summary_written_when_env_set(self):
        with TemporaryDirectory() as tmp:
            summary_file = Path(tmp) / "step_summary.md"
            record = {
                "started_at": "2026-12-25T10:00:00+00:00",
                "finished_at": "2026-12-25T10:00:05+00:00",
                "status": "degraded",
                "degraded_reasons": ["reader_unavailable"],
                "duration_sec": {"rss": 1.2, "summarize": 3.1, "render": 0.2, "total": 4.5},
                "freshness": {"newest_article_at": "2026-12-25T09:30:00+00:00", "newest_article_age_sec": 1800.0},
                "unavailable_feeds": [VNEXPRESS_RSS],
                "html_fetch_errors": {"total": 2, "by_publisher": {"VnExpress": {"timeout": 2}}},
                "nlp": {
                    "total_articles": 10,
                    "summarized_count": 7,
                    "prior_summarized_count": 8,
                    "fallback": {"total": 3, "buckets": {"fetch_error": 2, "gate_reject": 1, "runtime_error": 0}},
                    "ticker_coverage": {"tagged_articles": 2, "total_articles": 10, "rate": 0.2},
                },
            }
            with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary_file)}):
                wrote = ops.write_github_step_summary(record)
            self.assertTrue(wrote)
            content = summary_file.read_text(encoding="utf-8")
            self.assertIn("Market Brief Build Health", content)
            self.assertIn("degraded", content)
            self.assertIn("fetch_error=2", content)
            self.assertIn("survivorship bias", content)

    def test_actions_runs_api_metrics_and_cli_include_failures(self):
        runs = [
            {
                "id": 1, "event": "schedule", "status": "completed", "conclusion": "success",
                "created_at": "2026-12-24T00:00:00Z", "run_started_at": "2026-12-24T00:00:00Z", "updated_at": "2026-12-24T00:01:00Z",
            },
            {
                "id": 2, "event": "schedule", "status": "completed", "conclusion": "failure",
                "created_at": "2026-12-24T00:30:00Z", "run_started_at": "2026-12-24T00:30:00Z", "updated_at": "2026-12-24T00:30:30Z",
            },
            {
                "id": 3, "event": "workflow_dispatch", "status": "completed", "conclusion": "cancelled",
                "created_at": "2026-12-24T01:00:00Z", "run_started_at": "2026-12-24T01:00:00Z", "updated_at": "2026-12-24T01:02:00Z",
            },
            {
                "id": 4, "event": "push", "status": "completed", "conclusion": "success",
                "created_at": "2026-12-24T01:30:00Z", "run_started_at": "2026-12-24T01:30:00Z", "updated_at": "2026-12-24T01:33:00Z",
            },
            {
                "id": 5, "event": "schedule", "status": "completed", "conclusion": "skipped",
                "created_at": "2026-12-24T02:00:00Z", "run_started_at": "2026-12-24T02:00:00Z", "updated_at": "2026-12-24T02:00:05Z",
            },
        ]
        metrics = ops.analyze_actions_runs(runs)
        self.assertEqual(metrics["total_runs"], 5)
        self.assertEqual(metrics["update_success_rate"]["numerator"], 2)
        self.assertEqual(metrics["update_success_rate"]["denominator"], 4)
        self.assertEqual(metrics["update_success_rate"]["percent"], 50.0)
        self.assertEqual(metrics["by_event"]["schedule"], 3)
        self.assertEqual(metrics["duration_sec"]["all_completed"]["median"], 60.0)

        with TemporaryDirectory() as tmp:
            api_file = Path(tmp) / "actions-runs.json"
            out_md = Path(tmp) / "ops-report.md"
            api_file.write_text(json.dumps({"workflow_runs": runs}), encoding="utf-8")
            rc = ops.main(["--actions-runs-json", str(api_file), "--output", str(out_md)])
            self.assertEqual(rc, 0)
            report = out_md.read_text(encoding="utf-8")
            self.assertIn("50.0%", report)
            self.assertIn("`2/4`", report)
            self.assertIn("Failure/cancelled/timeout", report)

    def test_ops_main_respects_days_with_actions_runs_json_and_argv_none(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        recent = (now - timedelta(days=2)).isoformat()
        old = (now - timedelta(days=30)).isoformat()
        runs = [
            {
                "id": 1, "event": "schedule", "status": "completed", "conclusion": "success",
                "created_at": recent, "run_started_at": recent, "updated_at": (now - timedelta(days=2) + timedelta(seconds=45)).isoformat(),
            },
            {
                "id": 2, "event": "schedule", "status": "completed", "conclusion": "failure",
                "created_at": old, "run_started_at": old, "updated_at": (now - timedelta(days=30) + timedelta(seconds=20)).isoformat(),
            },
        ]
        with TemporaryDirectory() as tmp:
            api_file = Path(tmp) / "actions-runs.json"
            out_json = Path(tmp) / "ops-report.json"
            api_file.write_text(json.dumps({"workflow_runs": runs}), encoding="utf-8")
            fake_argv = [
                "ops.py",
                "--actions-runs-json", str(api_file),
                "--days", "7",
                "--format", "json",
                "--output", str(out_json),
            ]
            with patch("sys.argv", fake_argv):
                rc = ops.main()
            self.assertEqual(rc, 0)
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["actions"]["window_days"], 7)
            self.assertEqual(payload["actions"]["total_runs"], 1)
            self.assertEqual(payload["actions"]["update_success_rate"]["numerator"], 1)
            self.assertEqual(payload["actions"]["update_success_rate"]["denominator"], 1)

    def test_fallback_buckets_sum_invariant(self):
        articles = {
            "vn": [
                {"url": "https://vneconomy.vn/1.htm", "summary": "Tóm tắt hợp lệ."},
                {"url": "https://vneconomy.vn/2.htm", "summary_revision": "rev1", "summary": None},
                {"url": "https://vnexpress.net/3.html", "summary_retry_at": "2026-12-26T00:00:00+00:00"},
                {"url": "https://vneconomy.vn/4.htm"},
            ],
            "us": [],
        }
        stats = {"runtime_failed_urls": ["https://vneconomy.vn/4.htm"]}
        res = ops.classify_article_fallback_buckets(articles, stats)
        self.assertEqual(res["total"], 3)
        self.assertEqual(res["buckets"], {"fetch_error": 1, "gate_reject": 1, "runtime_error": 1})
        self.assertEqual(sum(res["buckets"].values()), res["total"])


if __name__ == "__main__":
    unittest.main()
