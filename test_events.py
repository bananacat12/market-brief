"""Unit tests for the offline lexical event clustering baseline (Session 1)."""

from itertools import permutations
from pathlib import Path
import random
import unittest

import events
from tickers import load_registry, tag_article


PILOT_PATH = Path(__file__).with_name("eval") / "dev_pilot.jsonl"


class EventsBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pilot = events.load_jsonl(PILOT_PATH)
        cls.by_id = {row["article_id"]: row for row in cls.pilot}
        cls.registry = load_registry()

    def test_typo_duplicate_merges(self):
        pair = [self.by_id["vn-20261222-03"], self.by_id["vn-20261222-04"]]
        clusters = events.cluster_articles(pair)
        self.assertEqual(len(clusters), 1)
        cluster = clusters[0]
        self.assertEqual(cluster["article_count"], 2)
        self.assertEqual(cluster["publisher_count"], 1)
        self.assertEqual(cluster["source_count"], 1)
        self.assertEqual(len(cluster["duplicate_urls"]), 1)
        self.assertEqual(set(cluster["article_urls"]), {a["url"] for a in pair})

    def test_cross_publisher_same_event_merges(self):
        pair = [self.by_id["us-20261218-01"], self.by_id["us-20261218-02"]]
        clusters = events.cluster_articles(pair)
        self.assertEqual(len(clusters), 1)
        cluster = clusters[0]
        self.assertEqual(cluster["article_count"], 2)
        self.assertEqual(cluster["publisher_count"], 2)
        self.assertEqual(cluster["source_count"], 2)
        self.assertEqual(cluster["duplicate_urls"], [])
        self.assertEqual(set(cluster["article_urls"]), {a["url"] for a in pair})

    def test_different_trading_sessions_stay_separate(self):
        sessions = [
            self.by_id["vn-20261221-01"],
            self.by_id["vn-20261222-02"],
            self.by_id["vn-20261223-01"],
        ]
        clusters = events.cluster_articles(sessions)
        self.assertEqual(len(clusters), 3)

        # Explicit date conflict must prevent merge even within 1 hour.
        art_a = {
            "url": "https://example.com/a.htm",
            "title": "VN-Index phiên 21/12 giảm về đáy 1600 điểm",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T01:00:00+00:00",
            "tickers_recomputed": [],
        }
        art_b = {
            "url": "https://example.com/b.htm",
            "title": "VN-Index phiên 22/12 giảm về đáy 1600 điểm",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": "2026-12-22T02:00:00+00:00",
            "tickers_recomputed": [],
        }
        sim = events.pair_similarity(art_a, art_b)
        self.assertTrue(sim["date_conflict"])
        self.assertEqual(sim["score"], 0.0)
        self.assertEqual(len(events.cluster_articles([art_a, art_b])), 2)

    def test_same_ticker_different_events_stay_separate(self):
        nvda_a = self.by_id["us-20261217-01"]
        nvda_b = self.by_id["us-20261219-01"]
        self.assertEqual(len(events.cluster_articles([nvda_a, nvda_b])), 2)

        # Even if moved within 10h (inside the 36h shared-ticker blocking window),
        # distinct events for the same company must stay separate.
        close_a = dict(nvda_a, published_at="2026-12-18T00:00:00+00:00")
        close_b = dict(nvda_b, published_at="2026-12-18T10:00:00+00:00")
        self.assertTrue(events.passes_blocking(close_a, close_b))
        self.assertEqual(len(events.cluster_articles([close_a, close_b])), 2)

    def test_input_order_invariance(self):
        baseline = events.cluster_articles(self.pilot)
        baseline_sig = [(c["event_id"], tuple(c["article_urls"])) for c in baseline]

        reversed_res = events.cluster_articles(list(reversed(self.pilot)))
        reversed_sig = [(c["event_id"], tuple(c["article_urls"])) for c in reversed_res]
        self.assertEqual(baseline_sig, reversed_sig)

        rng = random.Random(42)
        shuffled = list(self.pilot)
        rng.shuffle(shuffled)
        shuffled_res = events.cluster_articles(shuffled)
        shuffled_sig = [(c["event_id"], tuple(c["article_urls"])) for c in shuffled_res]
        self.assertEqual(baseline_sig, shuffled_sig)

    def test_pair_similarity_uses_title_only(self):
        art_a = {
            "url": "https://example.com/1.htm",
            "title": "LPBank lấy ý kiến cổ đông về tăng vốn điều lệ",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": "2026-12-23T02:00:00+00:00",
            "summary": "Câu tóm tắt hoàn toàn khác biệt một.",
            "tickers_recomputed": [],
        }
        art_b = {
            "url": "https://example.com/2.htm",
            "title": "Ông Lương Trí Thìn muốn mua 20 triệu cổ phiếu DXG",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": "2026-12-23T02:30:00+00:00",
            "summary": "Câu tóm tắt hoàn toàn giống hệt nhau để thử.",
            "tickers_recomputed": [],
        }
        sim_before = events.pair_similarity(art_a, art_b)
        art_a_dup_sum = dict(art_a, summary=art_b["summary"])
        sim_after = events.pair_similarity(art_a_dup_sum, art_b)
        self.assertEqual(sim_before, sim_after)
        self.assertEqual(len(events.cluster_articles([art_a_dup_sum, art_b])), 2)

    def test_blocking_windows_and_max_time_span(self):
        base = {
            "url": "https://example.com/base.htm",
            "title": "Nvidia công bố hợp tác mới",
            "publisher": "VnEconomy",
            "market": "us",
            "published_at": "2026-12-20T00:00:00+00:00",
            "tickers_recomputed": [],
        }
        same_mkt_18h = dict(base, url="https://example.com/m18.htm", published_at="2026-12-20T18:00:00+00:00")
        same_mkt_19h = dict(base, url="https://example.com/m19.htm", published_at="2026-12-20T19:00:00+00:00")
        cross_mkt = dict(base, url="https://example.com/vn.htm", market="vn", published_at="2026-12-20T01:00:00+00:00")
        self.assertTrue(events.passes_blocking(base, same_mkt_18h))
        self.assertFalse(events.passes_blocking(base, same_mkt_19h))
        self.assertFalse(events.passes_blocking(base, cross_mkt))

        tk_a = dict(base, url="https://example.com/t1.htm", tickers_recomputed=["us:NVDA"])
        tk_36h = dict(base, url="https://example.com/t36.htm", published_at="2026-12-21T12:00:00+00:00", tickers_recomputed=["us:NVDA"])
        tk_37h = dict(base, url="https://example.com/t37.htm", published_at="2026-12-21T13:00:00+00:00", tickers_recomputed=["us:NVDA"])
        self.assertTrue(events.passes_blocking(tk_a, tk_36h))
        self.assertFalse(events.passes_blocking(tk_a, tk_37h))

        # Tight max_time_span guard prevents merging even identical titles across span limit.
        span_clusters = events.cluster_articles([base, same_mkt_18h], market_max_span_hours=12.0)
        self.assertEqual(len(span_clusters), 2)

    def test_normalize_text_vietnamese_numbers_and_prefix(self):
        self.assertEqual(
            events.normalize_text("Blog chứng khoán: Có cầu bắt đáy quanh 1.600 điểm"),
            "co cau bat day quanh 1600 diem",
        )
        self.assertEqual(
            events.normalize_text("Hơn 1,5% vốn ngoại tại phiên 23/12/2026"),
            "hon 1.5% von ngoai tai phien 23/12/2026",
        )
        self.assertEqual(events.extract_explicit_dates("Ngày mai, 23/12/2026, giao dịch cuối"), {(23, 12)})

    def test_dev_pilot_dataset_and_exact_match_baseline(self):
        required_keys = {
            "article_id",
            "url",
            "title",
            "publisher",
            "market",
            "published_at",
            "tickers_in_cache",
            "tickers_recomputed",
            "gold_event_id",
            "sample_bucket",
            "label_note",
        }
        self.assertEqual(len(self.pilot), 20)
        self.assertEqual(len({row["gold_event_id"] for row in self.pilot}), 16)
        self.assertEqual(len({row["url"] for row in self.pilot}), 20)

        for row in self.pilot:
            self.assertEqual(set(row.keys()), required_keys)
            # Recomputed tickers in pilot must match title-based tag_article()
            # (or live summary-cache entry when the article was tagged from summary).
            expected_from_title = tag_article(
                {"title": row["title"], "market": row["market"], "summary": None},
                self.registry,
            )
            self.assertEqual(row["tickers_recomputed"], expected_from_title)

        exact_clusters = events.exact_match_clusters(self.pilot)
        self.assertEqual(len(exact_clusters), 20)

    def test_complete_linkage_prevents_chaining(self):
        art_a = {
            "url": "https://example.com/chain-a.htm",
            "title": "alpha beta gamma",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T01:00:00+00:00",
            "tickers_recomputed": [],
        }
        art_b = {
            "url": "https://example.com/chain-b.htm",
            "title": "alpha beta gamma epsilon zeta iota",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T02:00:00+00:00",
            "tickers_recomputed": [],
        }
        art_c = {
            "url": "https://example.com/chain-c.htm",
            "title": "epsilon zeta iota kappa",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": "2026-12-22T03:00:00+00:00",
            "tickers_recomputed": [],
        }
        sim_ab = events.pair_similarity(art_a, art_b)["score"]
        sim_bc = events.pair_similarity(art_b, art_c)["score"]
        sim_ac = events.pair_similarity(art_a, art_c)["score"]
        self.assertGreaterEqual(sim_ab, 0.45)
        self.assertGreaterEqual(sim_bc, 0.45)
        self.assertLess(sim_ac, 0.45)

        expected_sig = None
        for perm in permutations([art_a, art_b, art_c]):
            clusters = events.cluster_articles(list(perm), linkage="complete")
            self.assertTrue(all(c["article_count"] < 3 for c in clusters))
            self.assertEqual(len(clusters), 2)
            sig = [(c["event_id"], tuple(c["article_urls"])) for c in clusters]
            if expected_sig is None:
                expected_sig = sig
            else:
                self.assertEqual(sig, expected_sig)

    def test_average_linkage_mode_and_invalid_linkage(self):
        art_a = {
            "url": "https://example.com/avg-a.htm",
            "title": "alpha beta gamma",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T01:00:00+00:00",
            "tickers_recomputed": [],
        }
        art_b = {
            "url": "https://example.com/avg-b.htm",
            "title": "alpha beta gamma epsilon zeta iota",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T02:00:00+00:00",
            "tickers_recomputed": [],
        }
        art_c = {
            "url": "https://example.com/avg-c.htm",
            "title": "epsilon zeta iota kappa",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": "2026-12-22T03:00:00+00:00",
            "tickers_recomputed": [],
        }
        res_1 = events.cluster_articles([art_a, art_b, art_c], linkage="average", threshold=0.30)
        res_2 = events.cluster_articles([art_c, art_a, art_b], linkage="average", threshold=0.30)
        self.assertEqual(len(res_1), 1)
        self.assertEqual(res_1[0]["article_count"], 3)
        self.assertEqual(
            [(c["event_id"], tuple(c["article_urls"])) for c in res_1],
            [(c["event_id"], tuple(c["article_urls"])) for c in res_2],
        )
        with self.assertRaises(ValueError):
            events.cluster_articles([art_a, art_b], linkage="single")

    def test_article_count_and_publisher_count_separated(self):
        # (a) 2 non-duplicate articles from the same publisher.
        same_pub_non_dup = [
            {
                "url": "https://example.com/p1.htm",
                "title": "VN-Index đảo chiều tăng mạnh trong phiên chiều",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-22T08:00:00+00:00",
                "tickers_recomputed": [],
            },
            {
                "url": "https://example.com/p2.htm",
                "title": "VN-Index đảo chiều tăng mạnh nhờ nhóm ngân hàng",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-22T11:30:00+00:00",
                "tickers_recomputed": [],
            },
        ]
        clusters_a = events.cluster_articles(same_pub_non_dup)
        self.assertEqual(len(clusters_a), 1)
        self.assertEqual(clusters_a[0]["article_count"], 2)
        self.assertEqual(clusters_a[0]["publisher_count"], 1)
        self.assertEqual(clusters_a[0]["source_count"], 1)
        self.assertEqual(clusters_a[0]["duplicate_urls"], [])

        # (b) 2 same-publisher typo duplicates + 1 cross-publisher representative with summary.
        mixed = [
            dict(
                self.by_id["vn-20261222-03"],
                summary=None,
                url="https://vneconomy.vn/dup-1.htm",
                published_at="2026-12-22T09:00:00+00:00",
            ),
            dict(
                self.by_id["vn-20261222-04"],
                summary=None,
                url="https://vneconomy.vn/dup-2.htm",
                published_at="2026-12-22T09:30:00+00:00",
            ),
            {
                "url": "https://vnexpress.net/rep-with-summary.html",
                "title": "Có cầu bắt đáy quanh 1600 điểm",
                "publisher": "VnExpress",
                "market": "vn",
                "published_at": "2026-12-22T09:10:00+00:00",
                "summary": "Tóm tắt đã xác minh từ bài VnExpress.",
                "tickers_recomputed": [],
            },
        ]
        clusters_b = events.cluster_articles(mixed)
        self.assertEqual(len(clusters_b), 1)
        cluster_b = clusters_b[0]
        self.assertEqual(cluster_b["representative_url"], "https://vnexpress.net/rep-with-summary.html")
        self.assertEqual(cluster_b["article_count"], 3)
        self.assertEqual(cluster_b["publisher_count"], 2)
        self.assertEqual(cluster_b["source_count"], 2)
        self.assertEqual(len(cluster_b["duplicate_urls"]), 1)

    def test_duplicate_window_expanded_to_120_minutes(self):
        base = dict(self.by_id["vn-20261222-03"], published_at="2026-12-22T09:00:00+00:00")
        within_60m = dict(self.by_id["vn-20261222-04"], published_at="2026-12-22T10:00:00+00:00")
        beyond_180m = dict(self.by_id["vn-20261222-04"], published_at="2026-12-22T12:00:00+00:00")

        c_60 = events.cluster_articles([base, within_60m])
        self.assertEqual(len(c_60), 1)
        self.assertEqual(len(c_60[0]["duplicate_urls"]), 1)
        self.assertEqual(c_60[0]["article_count"], 2)
        self.assertEqual(c_60[0]["publisher_count"], 1)

        c_180 = events.cluster_articles([base, beyond_180m])
        self.assertEqual(len(c_180), 1)
        self.assertEqual(c_180[0]["duplicate_urls"], [])
        self.assertEqual(c_180[0]["article_count"], 2)
        self.assertEqual(c_180[0]["publisher_count"], 1)

    def test_typo_char_threshold_tightened_to_085_and_same_publisher_only(self):
        # char_sim in [0.75, 0.85) with score < 0.45 must NOT merge even for same publisher.
        mid_a = {
            "url": "https://example.com/mid-a.htm",
            "title": "VN-Index chứng khoán Việt Nam giảm",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T01:00:00+00:00",
            "tickers_recomputed": [],
        }
        mid_b = {
            "url": "https://example.com/mid-b.htm",
            "title": "VN-Index chứng khoán Việt Nam lao dốc",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T01:15:00+00:00",
            "tickers_recomputed": [],
        }
        mid_sim = events.pair_similarity(mid_a, mid_b)
        self.assertGreaterEqual(mid_sim["char_3gram_cosine"], 0.75)
        self.assertLess(mid_sim["char_3gram_cosine"], 0.85)
        self.assertLess(mid_sim["score"], 0.45)
        self.assertEqual(len(events.cluster_articles([mid_a, mid_b])), 2)

        # char_sim >= 0.85 with score < 0.45 merges for same publisher, NOT cross-publisher.
        hi_a = {
            "url": "https://example.com/hi-a.htm",
            "title": "Chứng khoán Mỹ phố Wall thị trường Mỹ tăng",
            "publisher": "VnEconomy",
            "market": "us",
            "published_at": "2026-12-22T01:00:00+00:00",
            "tickers_recomputed": [],
        }
        hi_b_same = {
            "url": "https://example.com/hi-b.htm",
            "title": "Chứng khoán Mỹ phố Wall thị trường Mỹ giảm mạnh",
            "publisher": "VnEconomy",
            "market": "us",
            "published_at": "2026-12-22T01:15:00+00:00",
            "tickers_recomputed": [],
        }
        hi_sim = events.pair_similarity(hi_a, hi_b_same)
        self.assertGreaterEqual(hi_sim["char_3gram_cosine"], 0.85)
        self.assertLess(hi_sim["score"], 0.45)
        self.assertEqual(len(events.cluster_articles([hi_a, hi_b_same])), 1)

        hi_b_cross = dict(hi_b_same, publisher="VnExpress")
        self.assertEqual(len(events.cluster_articles([hi_a, hi_b_cross])), 2)

    def test_multi_ticker_primary_vs_mentioned_and_threshold(self):
        art_many = {
            "url": "https://example.com/mt-1.htm",
            "title": "alpha beta gamma delta",
            "publisher": "VnEconomy",
            "market": "vn",
            "published_at": "2026-12-22T01:00:00+00:00",
            "tickers_recomputed": ["vn:FPT", "vn:HPG", "vn:VCB", "vn:VNM"],
        }
        art_other = {
            "url": "https://example.com/mt-2.htm",
            "title": "alpha beta omega sigma tau",
            "publisher": "VnExpress",
            "market": "vn",
            "published_at": "2026-12-22T02:00:00+00:00",
            "tickers_recomputed": ["vn:FPT"],
        }
        sim = events.pair_similarity(art_many, art_other)
        self.assertGreaterEqual(sim["score"], 0.45)
        self.assertLess(sim["score"], 0.60)
        # Default multi_ticker_threshold=0.60 keeps them separate.
        self.assertEqual(len(events.cluster_articles([art_many, art_other])), 2)

        # When multi_ticker_threshold is lowered, they merge; vn:FPT is in >50% so primary, others mentioned.
        merged = events.cluster_articles([art_many, art_other], multi_ticker_threshold=0.40)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["primary_tickers"], ["vn:FPT"])
        self.assertEqual(merged[0]["mentioned_tickers"], ["vn:HPG", "vn:VCB", "vn:VNM"])

    def test_cluster_diameter_span_cap_48h_vs_24h(self):
        # General market: pairwise gaps <= 18h pass blocking, total span = 26h > 24h must split.
        mkt = [
            {
                "url": "https://example.com/m1.htm",
                "title": "Nhóm ngân hàng dẫn dắt nhịp tăng",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-20T00:00:00+00:00",
                "tickers_recomputed": [],
            },
            {
                "url": "https://example.com/m2.htm",
                "title": "Nhóm ngân hàng dẫn dắt nhịp tăng",
                "publisher": "VnExpress",
                "market": "vn",
                "published_at": "2026-12-20T13:00:00+00:00",
                "tickers_recomputed": [],
            },
            {
                "url": "https://example.com/m3.htm",
                "title": "Nhóm ngân hàng dẫn dắt nhịp tăng",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-21T02:00:00+00:00",
                "tickers_recomputed": [],
            },
        ]
        # Complete linkage also checks m1 vs m3 (26h > 18h blocking window).
        self.assertEqual(len(events.cluster_articles(mkt)), 2)

        # Shared ticker: pairwise gaps <= 36h pass blocking; span = 30h <= 48h merges,
        # while with ticker_max_span_hours=24.0 it must split.
        tk = [
            dict(item, url=item["url"].replace("/m", "/t"), tickers_recomputed=["us:NVDA"])
            for item in mkt
        ]
        self.assertEqual(len(events.cluster_articles(tk)), 1)
        self.assertEqual(len(events.cluster_articles(tk, ticker_max_span_hours=24.0)), 2)

        # Span 50h > 48h splits even if blocking window is raised to 60h.
        tk_50 = [
            dict(tk[0], published_at="2026-12-20T00:00:00+00:00"),
            dict(tk[1], published_at="2026-12-21T01:00:00+00:00"),
            dict(tk[2], published_at="2026-12-22T02:00:00+00:00"),
        ]
        self.assertEqual(len(events.cluster_articles(tk_50, ticker_window_hours=60.0)), 2)


if __name__ == "__main__":
    unittest.main()
