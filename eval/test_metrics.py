"""Offline unit tests for GĐ2 evaluation framework (eval/*.py).

Zero network calls, zero model downloads.
"""

from __future__ import annotations

import json
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = Path(__file__).resolve().parent
for p in (str(REPO_ROOT), str(EVAL_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import collect_snapshot  # noqa: E402
import eval_clustering  # noqa: E402
import eval_summarization  # noqa: E402
import summarize  # noqa: E402
import tickers  # noqa: E402


PILOT_PATH = EVAL_DIR / "dev_pilot.jsonl"


def _load_pilot() -> list[dict]:
    return [
        json.loads(line)
        for line in PILOT_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class ClusteringMetricsTests(unittest.TestCase):
    def test_bcubed_and_pairwise_hand_checked_10_articles(self):
        # 10 articles: 8 singletons + 1 pair (a8, a9)
        gold = {f"a{i}": f"g{i}" for i in range(8)}
        gold["a8"] = "g_pair"
        gold["a9"] = "g_pair"

        all_single = {f"a{i}": f"s{i}" for i in range(10)}
        all_one = {f"a{i}": "one" for i in range(10)}

        # All-singleton: B-Cubed P=1.0, R=(8*1 + 2*0.5)/10 = 0.9, F1=18/19 (~0.947)
        bc_single = eval_clustering.bcubed_metrics(gold, all_single)
        self.assertAlmostEqual(bc_single["precision"], 1.0, places=9)
        self.assertAlmostEqual(bc_single["recall"], 0.9, places=9)
        self.assertAlmostEqual(bc_single["f1"], 18.0 / 19.0, places=9)

        # Pairwise exposes All-singleton as 0.0 despite B-Cubed F1 = 0.947!
        pw_single = eval_clustering.pairwise_metrics(gold, all_single)
        self.assertEqual((pw_single["tp"], pw_single["fp"], pw_single["fn"], pw_single["tn"]), (0, 0, 1, 44))
        self.assertEqual(pw_single["precision"], 0.0)
        self.assertEqual(pw_single["recall"], 0.0)
        self.assertEqual(pw_single["f1"], 0.0)

        # Gold vs Gold
        bc_gold = eval_clustering.bcubed_metrics(gold, gold)
        pw_gold = eval_clustering.pairwise_metrics(gold, gold)
        self.assertAlmostEqual(bc_gold["f1"], 1.0, places=9)
        self.assertAlmostEqual(pw_gold["f1"], 1.0, places=9)
        self.assertEqual(pw_gold["tp"], 1)

        # All-in-one: B-Cubed P=(8*0.1 + 2*0.2)/10 = 0.12, R=1.0
        bc_one = eval_clustering.bcubed_metrics(gold, all_one)
        self.assertAlmostEqual(bc_one["precision"], 0.12, places=9)
        self.assertAlmostEqual(bc_one["recall"], 1.0, places=9)
        pw_one = eval_clustering.pairwise_metrics(gold, all_one)
        self.assertEqual((pw_one["tp"], pw_one["fp"], pw_one["fn"], pw_one["tn"]), (1, 44, 0, 0))
        self.assertAlmostEqual(pw_one["precision"], 1.0 / 45.0, places=9)
        self.assertAlmostEqual(pw_one["recall"], 1.0, places=9)

    def test_bootstrap_ci_deterministic_and_bounded(self):
        gold = {f"a{i}": f"g{i}" for i in range(6)}
        gold["a6"] = "gp"
        gold["a7"] = "gp"
        pred = dict(gold)
        pred["a6"] = "solo6"

        ci1 = eval_clustering.bootstrap_clustering_ci(gold, pred, n_resamples=200, seed=123)
        ci2 = eval_clustering.bootstrap_clustering_ci(gold, pred, n_resamples=200, seed=123)
        self.assertEqual(ci1, ci2)

        for family in ("bcubed", "pairwise"):
            for metric in ("precision", "recall", "f1"):
                lo, hi = ci1[family][metric]
                self.assertGreaterEqual(lo, 0.0)
                self.assertLessEqual(lo, hi)
                self.assertLessEqual(hi, 1.0)

        # Empty input edge case must not raise ZeroDivisionError.
        empty_ci = eval_clustering.bootstrap_clustering_ci({}, {}, n_resamples=50, seed=1)
        self.assertEqual(empty_ci["bcubed"]["f1"], [0.0, 0.0])
        self.assertEqual(empty_ci["pairwise"]["f1"], [0.0, 0.0])

    def test_cohens_kappa(self):
        self.assertAlmostEqual(eval_clustering.cohens_kappa([1, 0, 1, 0], [1, 0, 1, 0]), 1.0)
        self.assertAlmostEqual(eval_clustering.cohens_kappa([1, 1, 0, 0], [1, 0, 1, 0]), 0.0)
        # Observed = 3/4 = 0.75, p_a(1)=0.75, p_b(1)=0.5 => p_e = 0.375 + 0.125 = 0.5 => k = 0.5
        self.assertAlmostEqual(eval_clustering.cohens_kappa([1, 1, 1, 0], [1, 1, 0, 0]), 0.5)
        with self.assertRaises(ValueError):
            eval_clustering.cohens_kappa([1], [1, 0])

    def test_eval_clustering_on_dev_pilot_and_slices(self):
        pilot = _load_pilot()
        report = eval_clustering.evaluate_all_systems(pilot, n_resamples=100, seed=7)

        ds = report["dataset_summary"]
        self.assertEqual(ds["article_count"], 20)
        self.assertEqual(ds["gold_event_count"], 16)
        self.assertEqual(ds["multi_article_event_count"], 4)
        self.assertEqual(ds["positive_pairs"], 4)
        self.assertTrue(ds["thin_sample_warning"])

        t1 = report["tier1_tickers"]
        self.assertEqual(t1["tickers_version"], tickers.TICKERS_VERSION)
        self.assertEqual(t1["coverage"]["denominator"], 20)

        lex = report["systems"]["lexical"]
        self.assertEqual(lex["blocking_recall"]["numerator"], 4)
        self.assertEqual(lex["blocking_recall"]["denominator"], 4)
        self.assertAlmostEqual(lex["blocking_recall"]["rate"], 1.0)

        slices = lex["positive_slices"]
        total_sliced = sum(slices[k]["total"] for k in slices)
        self.assertEqual(total_sliced, ds["positive_pairs"])
        self.assertEqual(slices["same_publisher_duplicate"]["total"], 1)
        self.assertEqual(slices["same_publisher_duplicate"]["tp"], 1)
        self.assertEqual(slices["cross_publisher_same_event"]["total"], 3)
        self.assertEqual(slices["cross_publisher_same_event"]["tp"], 1)

        # Lexical must beat All-singleton and Exact-match on Pairwise F1.
        self.assertGreater(
            lex["pairwise"]["f1"],
            report["systems"]["exact_match"]["pairwise"]["f1"],
        )
        self.assertEqual(report["systems"]["all_singleton"]["pairwise"]["f1"], 0.0)

    def test_hard_negatives_evaluated_separately(self):
        pilot = _load_pilot()
        hn_pairs = [
            {
                "article_a_id": "vn-20261222-02",
                "article_b_id": "vn-20261223-01",
                "category": "adjacent_trading_day",
                "reason": "Khác phiên 22/12 vs 23/12",
            },
            {
                "article_a_id": "us-20261217-01",
                "article_b_id": "us-20261219-01",
                "category": "same_ticker_diff_event",
                "reason": "Cùng mã us:NVDA nhưng khác chủ đề",
            },
        ]
        rep_without = eval_clustering.evaluate_all_systems(pilot, n_resamples=50, seed=42)
        rep_with = eval_clustering.evaluate_all_systems(
            pilot, hard_negative_pairs=hn_pairs, n_resamples=50, seed=42
        )

        # Overall B-Cubed / Pairwise must be completely unchanged by adding hard_negatives.
        self.assertEqual(
            rep_without["systems"]["lexical"]["bcubed"],
            rep_with["systems"]["lexical"]["bcubed"],
        )
        self.assertEqual(
            rep_without["systems"]["lexical"]["pairwise"],
            rep_with["systems"]["lexical"]["pairwise"],
        )

        hn = rep_with["systems"]["lexical"]["hard_negatives"]
        self.assertEqual(hn["total_pairs"], 2)
        self.assertEqual(hn["false_merges"], 0)
        self.assertEqual(hn["false_merge_rate"], 0.0)
        self.assertEqual(set(hn["by_category"].keys()), {"adjacent_trading_day", "same_ticker_diff_event"})

        # Direct test when a pair IS falsely merged.
        bad_pred = {a["article_id"]: a["gold_event_id"] for a in pilot}
        bad_pred["vn-20261223-01"] = bad_pred["vn-20261222-02"]
        hn_bad = eval_clustering.evaluate_hard_negatives(pilot, bad_pred, hn_pairs)
        self.assertEqual(hn_bad["false_merges"], 1)
        self.assertAlmostEqual(hn_bad["false_merge_rate"], 0.5)

    def test_split_leakage_audit_and_filter(self):
        dev = [
            {
                "article_id": "d1",
                "url": "https://vneconomy.vn/d1.htm",
                "published_at": "2026-12-20T00:00:00+00:00",
                "gold_event_id": "evt-shared",
            },
            {
                "article_id": "d2",
                "url": "https://vneconomy.vn/d2.htm",
                "published_at": "2026-12-20T12:00:00+00:00",
                "gold_event_id": "evt-dev-only",
            },
        ]
        holdout_leaky = [
            {
                "article_id": "h1",
                "url": "https://vnexpress.net/h1.html",
                "published_at": "2026-12-22T06:00:00+00:00",  # 42h gap (< 48h)
                "gold_event_id": "evt-shared",
            },
            {
                "article_id": "h2",
                "url": "https://vnexpress.net/h2.html",
                "published_at": "2026-12-22T14:00:00+00:00",  # 50h gap (>= 48h)
                "gold_event_id": "evt-hold-clean",
            },
            {
                "article_id": "h3",
                "url": "https://vneconomy.vn/d2.htm",  # duplicate URL with dev
                "published_at": "2026-12-22T15:00:00+00:00",
                "gold_event_id": "evt-new-id",
            },
        ]
        audit_bad = eval_clustering.check_split_leakage(dev, holdout_leaky, embargo_hours=48.0)
        self.assertFalse(audit_bad["clean"])
        self.assertEqual(audit_bad["overlapping_event_ids"], ["evt-shared"])
        self.assertEqual(audit_bad["overlapping_urls"], ["https://vneconomy.vn/d2.htm"])
        self.assertFalse(audit_bad["embargo_ok"])
        self.assertAlmostEqual(audit_bad["embargo_gap_hours"], 42.0)

        cleaned, stats = eval_clustering.filter_leaky_holdout(dev, holdout_leaky)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned[0]["article_id"], "h2")
        self.assertEqual(stats["dropped_articles_count"], 2)
        self.assertEqual(stats["dropped_events_count"], 2)

        audit_clean = eval_clustering.check_split_leakage(dev, cleaned, embargo_hours=48.0)
        self.assertTrue(audit_clean["clean"])
        self.assertEqual(audit_clean["overlapping_event_count"], 0)
        self.assertTrue(audit_clean["embargo_ok"])

    def test_sample_multinomial_knuth_poisson_branch(self):
        n = 10000
        counts = (5, 2, 3, 9990)
        rng_a = random.Random(2026)
        rng_b = random.Random(2026)
        draw_a = eval_clustering._sample_multinomial(n, counts, rng_a)
        draw_b = eval_clustering._sample_multinomial(n, counts, rng_b)
        self.assertEqual(draw_a, draw_b)
        self.assertEqual(sum(draw_a), n)
        self.assertTrue(all(x >= 0 for x in draw_a))

        rng = random.Random(7)
        totals = [0, 0, 0, 0]
        trials = 500
        for _ in range(trials):
            d = eval_clustering._sample_multinomial(n, counts, rng)
            self.assertEqual(sum(d), n)
            self.assertTrue(all(x >= 0 for x in d))
            for i in range(4):
                totals[i] += d[i]
        means = [t / trials for t in totals]
        self.assertAlmostEqual(means[0], 5.0, delta=0.6)
        self.assertAlmostEqual(means[1], 2.0, delta=0.4)
        self.assertAlmostEqual(means[2], 3.0, delta=0.5)
        self.assertAlmostEqual(means[3], 9990.0, delta=1.2)

    def test_blocking_recall_syncs_with_window_config(self):
        pair = [
            {
                "article_id": "bw-1",
                "url": "https://vneconomy.vn/bw-1.htm",
                "title": "Thanh khoản thị trường suy giảm mạnh trong phiên",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-22T01:00:00+00:00",
                "gold_event_id": "evt-bw",
                "sample_bucket": "same_event_cross_source",
            },
            {
                "article_id": "bw-2",
                "url": "https://vnexpress.net/bw-2.html",
                "title": "Thanh khoản thị trường suy giảm mạnh trong phiên",
                "publisher": "VnExpress",
                "market": "vn",
                "published_at": "2026-12-22T11:00:00+00:00",
                "gold_event_id": "evt-bw",
                "sample_bucket": "same_event_cross_source",
            },
        ]

        rep_wide = eval_clustering.evaluate_all_systems(
            pair, market_window_hours=18.0, n_resamples=20, seed=1
        )
        lex_wide = rep_wide["systems"]["lexical"]
        self.assertEqual((lex_wide["blocking_recall"]["numerator"], lex_wide["blocking_recall"]["denominator"]), (1, 1))
        self.assertAlmostEqual(lex_wide["positive_slices"]["cross_publisher_same_event"]["blocking_recall"], 1.0)

        rep_tight = eval_clustering.evaluate_all_systems(
            pair, market_window_hours=6.0, n_resamples=20, seed=1
        )
        lex_tight = rep_tight["systems"]["lexical"]
        self.assertEqual((lex_tight["blocking_recall"]["numerator"], lex_tight["blocking_recall"]["denominator"]), (0, 1))
        self.assertAlmostEqual(lex_tight["positive_slices"]["cross_publisher_same_event"]["blocking_recall"], 0.0)
        self.assertEqual(len(lex_tight["false_negatives"]), 1)
        self.assertEqual(lex_tight["false_negatives"][0]["cause"], "blocked_by_time_or_ticker")


class SnapshotCollectorTests(unittest.TestCase):
    def test_collect_and_verify_snapshot_separates_fulltext_and_detects_tamper(self):
        records = [
            {
                "url": "https://vneconomy.vn/a1.htm",
                "title": "VN-Index tăng mạnh trong phiên cuối tuần",
                "publisher": "VnEconomy",
                "market": "vn",
                "published_at": "2026-12-23T08:00:00+00:00",
                "tickers": ["vn:STALE_FAKE"],
            },
            {
                "url": "https://vnexpress.net/a2.html",
                "title": "Cổ phiếu Nvidia phục hồi mạnh trong phiên",
                "publisher": "VnExpress",
                "market": "us",
                "published_at": "2026-12-23T09:00:00+00:00",
            },
        ]

        def fake_fetcher(url: str) -> list[str]:
            if url.endswith("a1.htm"):
                return ["Đoạn một của bài VnEconomy.", "Đoạn hai của bài VnEconomy."]
            err = OSError("403 Client Error")
            err.response = type("Resp", (), {"status_code": 403})()
            raise err

        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            manifest_path = tmp_path / "manifest.json"
            local_dir = tmp_path / "local"
            manifest = collect_snapshot.collect_snapshot(
                records,
                "test-v1",
                manifest_path,
                local_dir,
                fetch=True,
                fetcher=fake_fetcher,
            )

            self.assertEqual(manifest["tickers_version"], tickers.TICKERS_VERSION)
            self.assertIsNotNone(manifest["tickers_registry_sha256"])
            self.assertEqual(manifest["counts"]["total"], 2)
            self.assertEqual(manifest["counts"]["by_fetch_status"], {"error": 1, "ok": 1})

            # Manifest must NEVER contain full-text paragraphs or stale tickers.
            for item in manifest["items"]:
                self.assertNotIn("paragraphs", item)
                self.assertNotIn("tickers", item)
                self.assertNotIn("vn:STALE_FAKE", item["tickers_from_title"])

            by_url = {item["url"]: item for item in manifest["items"]}
            self.assertEqual(by_url["https://vnexpress.net/a2.html"]["http_status"], 403)
            self.assertEqual(by_url["https://vnexpress.net/a2.html"]["error_type"], "http_error")
            self.assertEqual(by_url["https://vnexpress.net/a2.html"]["tickers_from_title"], ["us:NVDA"])

            local_file = local_dir / "paragraphs.jsonl"
            self.assertTrue(local_file.exists())
            ok_check = collect_snapshot.verify_local_snapshot(manifest_path, local_file)
            self.assertTrue(ok_check["ok"])
            self.assertEqual(ok_check["checked"], 1)

            # Tamper with local paragraphs -> SHA-256 mismatch detected.
            tampered = json.loads(local_file.read_text(encoding="utf-8").strip())
            tampered["paragraphs"][0] = "Nội dung đã bị chỉnh sửa."
            local_file.write_text(json.dumps(tampered, ensure_ascii=False) + "\n", encoding="utf-8")
            bad_check = collect_snapshot.verify_local_snapshot(manifest_path, local_file)
            self.assertFalse(bad_check["ok"])
            self.assertEqual(bad_check["mismatched"], ["https://vneconomy.vn/a1.htm"])


class SummarizationMetricsTests(unittest.TestCase):
    def test_synchronized_1024_truncation_excludes_tail_sentence_from_all_methods(self):
        # First sentence is anaphoric (rejected by source_match); valid sentence sits past token limit.
        first_anaphora = "Điều này gây áp lực lớn lên tâm lý nhà đầu tư toàn thị trường."
        filler = " ".join(["từ"] * 60) + "."
        late_valid = "VN-Index tăng 1,5% khi đóng cửa phiên giao dịch ngày hôm nay."

        items = [
            {
                "article_id": "s1",
                "url": "https://vneconomy.vn/s1.htm",
                "title": "VN-Index tăng mạnh cuối phiên",
                "publisher": "VnEconomy",
                "market": "vn",
                "fetch_status": "ok",
            }
        ]
        paragraphs = {items[0]["url"]: [first_anaphora, filler, late_valid]}

        report = eval_summarization.evaluate_summarization(
            items,
            paragraphs,
            max_tokens=40,
            bartpho_scorer=lambda ev, cands: [0.0 for _ in cands],
        )
        for method in eval_summarization.ALL_METHODS:
            pred = report["methods"][method]["predictions"][0]
            self.assertEqual(pred["status"], "gate_reject", msg=f"method={method}")
            self.assertIsNone(pred["summary"])

    def test_four_methods_differentiate_correctly(self):
        title = "Nvidia mất gần một nửa giá trị vốn hóa thị trường"
        s0_anaphora = "Điều này khiến giới phân tích bất ngờ trong nhiều tuần qua."
        s1_generic = "Một số chuyên gia nhận định dòng tiền sẽ sớm phân hóa trở lại."
        s2_title_hit = "Giá trị vốn hóa thị trường của Nvidia giảm gần một nửa sau hai tháng."
        s3_bartpho_pick = "Nhiều quỹ đầu tư công nghệ lớn vẫn giữ tỷ trọng cổ phiếu ở mức ổn định."

        evidence = [s0_anaphora, s1_generic, s2_title_hit, s3_bartpho_pick]
        cands = eval_summarization.extract_candidates(title, evidence)
        self.assertEqual(cands, [s1_generic, s2_title_hit, s3_bartpho_pick])

        self.assertIsNone(eval_summarization.run_lead1_raw(title, evidence))
        self.assertEqual(eval_summarization.run_first_valid_candidate(title, evidence, cands), s1_generic)
        self.assertEqual(eval_summarization.run_title_overlap_candidate(title, evidence, cands), s2_title_hit)
        self.assertEqual(
            eval_summarization.run_bartpho_reranker(
                title, evidence, cands, scorer=lambda ev, cs: [-2.0, -1.5, -0.2]
            ),
            s3_bartpho_pick,
        )

    def test_error_buckets_partition_rubric_metrics_latency_and_blind_export(self):
        items = [
            {
                "article_id": "a1",
                "url": "https://vneconomy.vn/a1.htm",
                "title": "VN-Index tăng mạnh",
                "publisher": "VnEconomy",
                "market": "vn",
                "fetch_status": "ok",
            },
            {
                "article_id": "a2",
                "url": "https://vnexpress.net/a2.html",
                "title": "Giá dầu biến động",
                "publisher": "VnExpress",
                "market": "us",
                "fetch_status": "error",
                "error_type": "http_error",
            },
            {
                "article_id": "a3",
                "url": "https://vneconomy.vn/a3.htm",
                "title": "Tin ngắn không đạt gate",
                "publisher": "VnEconomy",
                "market": "vn",
                "fetch_status": "ok",
            },
        ]
        s_ok = "VN-Index đóng cửa tăng 1,2% nhờ lực cầu quay lại nhóm cổ phiếu ngân hàng."
        paragraphs = {
            "https://vneconomy.vn/a1.htm": [s_ok],
            "https://vneconomy.vn/a3.htm": ["Ngắn gọn."],  # < 8 words => gate_reject
        }
        rubric = {
            ("https://vneconomy.vn/a1.htm", "first_valid_candidate"): {
                "main_idea_ok": True,
                "subject_ok": True,
                "numbers_ok": True,
            },
            ("https://vneconomy.vn/a1.htm", "title_overlap_candidate"): {
                "main_idea_ok": True,
                "subject_ok": False,  # must fail AND rubric
                "numbers_ok": True,
            },
        }
        report = eval_summarization.evaluate_summarization(
            items,
            paragraphs,
            bartpho_scorer=None,
            bartpho_error="missing_keys",
            cold_start_ms=1234.5,
            rubric_by_key=rubric,
        )

        for method in eval_summarization.ALL_METHODS:
            overall = report["methods"][method]["error_buckets"]["overall"]
            total_buckets = sum(overall[k]["numerator"] for k in ("ok", "fetch_error", "gate_reject", "runtime_error"))
            self.assertEqual(total_buckets, 3)
            for pub, pub_data in report["methods"][method]["error_buckets"]["by_publisher"].items():
                pub_sum = sum(pub_data[k]["numerator"] for k in ("ok", "fetch_error", "gate_reject", "runtime_error"))
                self.assertEqual(pub_sum, pub_data["total"], msg=f"{method} / {pub}")

        fvc = report["methods"]["first_valid_candidate"]["metrics"]
        self.assertEqual((fvc["fallback_rate"]["numerator"], fvc["fallback_rate"]["denominator"]), (2, 3))
        self.assertEqual(
            (fvc["rubric_pass_given_summarized"]["numerator"], fvc["rubric_pass_given_summarized"]["denominator"]),
            (1, 1),
        )
        self.assertEqual(
            (fvc["end_to_end_usable_rate"]["numerator"], fvc["end_to_end_usable_rate"]["denominator"]),
            (1, 3),
        )

        toc = report["methods"]["title_overlap_candidate"]["metrics"]
        self.assertEqual(toc["rubric_pass_given_summarized"]["numerator"], 0)
        self.assertEqual(toc["rubric_pass_given_summarized"]["rate"], 0.0)

        bart = report["methods"]["bartpho_reranker"]
        self.assertEqual(bart["error_buckets"]["overall"]["runtime_error"]["numerator"], 2)
        self.assertEqual(bart["error_buckets"]["overall"]["fetch_error"]["numerator"], 1)
        self.assertEqual(bart["latency"]["cold_start_ms"], 1234.5)
        self.assertEqual(report["metadata"]["adapter_sha256"] is not None, summarize.ADAPTER_BUNDLE.exists())

        # Blind sheet export includes title, hides method names, and round-trips via --blind-key.
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sheet_path = tmp_path / "blind.jsonl"
            key_path = tmp_path / "blind.key.json"
            rows, mapping = eval_summarization.export_blind_sheet(report, sheet_path, key_path, seed=99)
            self.assertEqual(len(rows), 3)  # lead1_raw, first_valid, title_overlap on a1
            self.assertEqual(len(mapping), 3)
            for row in rows:
                self.assertNotIn("method", row)
                self.assertEqual(row["title"], "VN-Index tăng mạnh")
                self.assertIn(row["blind_id"], mapping)

            # Without --blind-key, annotated blind_id rows must raise ValueError.
            annotated = []
            for row in rows:
                copy = dict(row)
                method = mapping[row["blind_id"]]["method"]
                if method == "first_valid_candidate":
                    copy.update(main_idea_ok=True, subject_ok=True, numbers_ok=True)
                elif method == "title_overlap_candidate":
                    copy.update(main_idea_ok=True, subject_ok=False, numbers_ok=True)
                # Leave lead1_raw unannotated (None flags) to verify it is skipped.
                annotated.append(copy)
            sheet_path.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in annotated),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                eval_summarization.load_rubric_jsonl(sheet_path)

            decoded = eval_summarization.load_rubric_jsonl(sheet_path, blind_key_path=key_path)
            self.assertEqual(len(decoded), 2)
            self.assertIn(("https://vneconomy.vn/a1.htm", "first_valid_candidate"), decoded)
            self.assertIn(("https://vneconomy.vn/a1.htm", "title_overlap_candidate"), decoded)

            # End-to-end CLI check with --rubric + --blind-key.
            manifest_path = tmp_path / "manifest.json"
            local_path = tmp_path / "paragraphs.jsonl"
            json_out = tmp_path / "out.json"
            manifest_path.write_text(
                json.dumps({"dataset_version": "blind-cli-test", "items": items}, ensure_ascii=False),
                encoding="utf-8",
            )
            local_path.write_text(
                "".join(
                    json.dumps({"url": u, "paragraphs": ps}, ensure_ascii=False) + "\n"
                    for u, ps in paragraphs.items()
                ),
                encoding="utf-8",
            )
            rc = eval_summarization.main(
                [
                    "--manifest", str(manifest_path),
                    "--local-paragraphs", str(local_path),
                    "--methods", "first_valid_candidate", "title_overlap_candidate",
                    "--rubric", str(sheet_path),
                    "--blind-key", str(key_path),
                    "--json-out", str(json_out),
                ]
            )
            self.assertEqual(rc, 0)
            cli_report = json.loads(json_out.read_text(encoding="utf-8"))
            cli_fvc = cli_report["methods"]["first_valid_candidate"]["metrics"]
            cli_toc = cli_report["methods"]["title_overlap_candidate"]["metrics"]
            self.assertEqual((cli_fvc["rubric_pass_given_summarized"]["numerator"], cli_fvc["rubric_pass_given_summarized"]["denominator"]), (1, 1))
            self.assertEqual((cli_fvc["end_to_end_usable_rate"]["numerator"], cli_fvc["end_to_end_usable_rate"]["denominator"]), (1, 3))
            self.assertEqual((cli_toc["rubric_pass_given_summarized"]["numerator"], cli_toc["rubric_pass_given_summarized"]["denominator"]), (0, 1))
            self.assertEqual((cli_toc["end_to_end_usable_rate"]["numerator"], cli_toc["end_to_end_usable_rate"]["denominator"]), (0, 3))

    def test_bartpho_cached_modes_error_buckets_and_4method_blind_sheet(self):
        items = [
            {
                "article_id": "c1",
                "url": "https://vneconomy.vn/c1.htm",
                "title": "VN-Index tăng mạnh",
                "publisher": "VnEconomy",
                "market": "vn",
                "fetch_status": "ok",
            },
            {
                "article_id": "c2",
                "url": "https://vnexpress.net/c2.html",
                "title": "Cổ phiếu ngân hàng hồi phục",
                "publisher": "VnExpress",
                "market": "vn",
                "fetch_status": "ok",
            },
            {
                "article_id": "c3",
                "url": "https://vnexpress.net/c3.html",
                "title": "Bài lỗi retry",
                "publisher": "VnExpress",
                "market": "vn",
                "fetch_status": "ok",
            },
            {
                "article_id": "c4",
                "url": "https://vneconomy.vn/c4.htm",
                "title": "Bài null đã kiểm tra",
                "publisher": "VnEconomy",
                "market": "vn",
                "fetch_status": "ok",
            },
            {
                "article_id": "c5",
                "url": "https://vnexpress.net/c5.html",
                "title": "Bài lỗi fetch local",
                "publisher": "VnExpress",
                "market": "vn",
                "fetch_status": "error",
                "error_type": "selector_empty",
            },
        ]
        s1 = "VN-Index đóng cửa tăng 1,2% nhờ lực cầu quay lại nhóm cổ phiếu ngân hàng."
        s2 = "Nhiều cổ phiếu ngân hàng lớn ghi nhận thanh khoản tăng tích cực trong phiên chiều."
        s_recheck = "Cổ phiếu ngân hàng dẫn dắt nhịp hồi phục của thị trường trong phiên hôm nay."
        paragraphs = {
            "https://vneconomy.vn/c1.htm": [s1],
            "https://vnexpress.net/c2.html": [s2],
            "https://vnexpress.net/c3.html": [s2],
            "https://vneconomy.vn/c4.htm": [s1],
        }
        cache = {
            "https://vneconomy.vn/c1.htm": {"summary": s1, "summary_to_recheck": "Câu phụ bỏ qua."},
            "https://vnexpress.net/c2.html": {"summary": None, "summary_to_recheck": s_recheck},
            "https://vnexpress.net/c3.html": {"summary": None, "summary_retry_at": "2026-12-23T19:00:00+00:00"},
            "https://vneconomy.vn/c4.htm": {"summary": None, "summary_checked_at": "2026-12-23T15:00:00+00:00"},
            "https://vnexpress.net/c5.html": {"summary": None, "summary_retry_at": "2026-12-23T19:00:00+00:00"},
        }

        # Missing summary_cache must record clean runtime_error for all articles.
        rep_missing = eval_summarization.evaluate_summarization(
            items, paragraphs, methods=("bartpho_cached",), summary_cache=None
        )
        missing_eb = rep_missing["methods"]["bartpho_cached"]["error_buckets"]["overall"]
        self.assertEqual(missing_eb["runtime_error"]["numerator"], 5)

        methods_4 = ("lead1_raw", "first_valid_candidate", "title_overlap_candidate", "bartpho_cached")
        rep = eval_summarization.evaluate_summarization(
            items,
            paragraphs,
            methods=methods_4,
            summary_cache=cache,
            summary_cache_sha256="abc123",
        )
        self.assertEqual(rep["metadata"]["summary_cache_sha256"], "abc123")

        bc = rep["methods"]["bartpho_cached"]
        preds = {p["article_id"]: p for p in bc["predictions"]}
        self.assertEqual((preds["c1"]["status"], preds["c1"]["cached_source"], preds["c1"]["summary"]), ("ok", "summary", s1))
        self.assertTrue(preds["c1"]["verbatim_ok"])
        self.assertEqual(
            (preds["c2"]["status"], preds["c2"]["cached_source"], preds["c2"]["summary"]),
            ("ok", "summary_to_recheck", s_recheck),
        )
        self.assertEqual(preds["c3"]["status"], "fetch_error")
        self.assertEqual(preds["c3"]["error_detail"], "cached_fetch_retry")
        self.assertEqual(preds["c4"]["status"], "gate_reject")
        self.assertEqual(preds["c4"]["error_detail"], "cached_null")
        self.assertEqual(preds["c5"]["status"], "fetch_error")
        self.assertEqual(preds["c5"]["error_detail"], "selector_empty")

        overall = bc["error_buckets"]["overall"]
        self.assertEqual(
            sum(overall[k]["numerator"] for k in ("ok", "fetch_error", "gate_reject", "runtime_error")),
            5,
        )
        self.assertEqual(overall["ok"]["numerator"], 2)
        self.assertEqual(overall["fetch_error"]["numerator"], 2)
        self.assertEqual(overall["gate_reject"]["numerator"], 1)
        for pub, pub_data in bc["error_buckets"]["by_publisher"].items():
            self.assertEqual(
                sum(pub_data[k]["numerator"] for k in ("ok", "fetch_error", "gate_reject", "runtime_error")),
                pub_data["total"],
                msg=f"publisher={pub}",
            )

        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sheet_path = tmp_path / "blind_4.jsonl"
            key_path = tmp_path / "blind_4.key.json"
            rows, mapping = eval_summarization.export_blind_sheet(rep, sheet_path, key_path, seed=42)
            # lead1=4, first_valid=4, title_overlap=4, bartpho_cached=2 => 14 rows
            self.assertEqual(len(rows), 14)
            self.assertEqual(len(mapping), 14)
            self.assertEqual({m["method"] for m in mapping.values()}, set(methods_4))
            for row in rows:
                self.assertNotIn("method", row)
                self.assertNotIn("cached_source", row)

            # CLI round-trip with --summary-cache and decoded blind rubric.
            annotated = []
            for row in rows:
                copy = dict(row)
                info = mapping[row["blind_id"]]
                if info["method"] == "bartpho_cached":
                    copy.update(
                        main_idea_ok=True,
                        subject_ok=(info["url"].endswith("c1.htm")),
                        numbers_ok=True,
                    )
                annotated.append(copy)
            sheet_path.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in annotated),
                encoding="utf-8",
            )
            manifest_path = tmp_path / "manifest.json"
            local_path = tmp_path / "paragraphs.jsonl"
            cache_path = tmp_path / "summary-cache.json"
            json_out = tmp_path / "out.json"
            manifest_path.write_text(
                json.dumps({"dataset_version": "cache-cli-test", "items": items}, ensure_ascii=False),
                encoding="utf-8",
            )
            local_path.write_text(
                "".join(
                    json.dumps({"url": u, "paragraphs": ps}, ensure_ascii=False) + "\n"
                    for u, ps in paragraphs.items()
                ),
                encoding="utf-8",
            )
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

            rc = eval_summarization.main(
                [
                    "--manifest", str(manifest_path),
                    "--local-paragraphs", str(local_path),
                    "--methods", *methods_4,
                    "--summary-cache", str(cache_path),
                    "--rubric", str(sheet_path),
                    "--blind-key", str(key_path),
                    "--json-out", str(json_out),
                ]
            )
            self.assertEqual(rc, 0)
            cli_report = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertIsNotNone(cli_report["metadata"]["summary_cache_sha256"])
            cli_bc = cli_report["methods"]["bartpho_cached"]["metrics"]
            self.assertEqual(
                (cli_bc["rubric_pass_given_summarized"]["numerator"], cli_bc["rubric_pass_given_summarized"]["denominator"]),
                (1, 2),
            )
            self.assertEqual(
                (cli_bc["end_to_end_usable_rate"]["numerator"], cli_bc["end_to_end_usable_rate"]["denominator"]),
                (1, 5),
            )


if __name__ == "__main__":
    unittest.main()
