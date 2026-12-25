"""Offline evaluation harness for event clustering (GĐ2).

Reports:
- B-Cubed & Pairwise (P/R/F1) with 95% bootstrap CI
- All-singleton vs Exact-match vs Lexical clustering on identical inputs
- Positive-pair slices: same-publisher duplicate vs cross-publisher same-event
- 3-tier diagnostics: Tier 1 ticker coverage/quality, Tier 2 blocking recall,
  Tier 3 clustering metrics + FN cause breakdown (Embedding Gate check)
- Separate Hard Negatives False Merge Rate (never mixed into overall scores)
- Anti-leakage split audit (0 overlapping gold_event_id / URL + embargo >= 48h)
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import random
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import events  # noqa: E402
import tickers  # noqa: E402


DEFAULT_MIN_POSITIVE_PAIRS = 15
DEFAULT_EMBARGO_HOURS = 48.0


def _ratio(num: int | float, den: int | float) -> float:
    return (num / den) if den else 0.0


def _f1(precision: float, recall: float) -> float:
    return (2.0 * precision * recall / (precision + recall)) if (precision + recall) else 0.0


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _per_item_bcubed(gold_by_id: dict[str, str], pred_by_id: dict[str, str]) -> list[tuple[float, float]]:
    if set(gold_by_id.keys()) != set(pred_by_id.keys()):
        raise ValueError("gold_by_id and pred_by_id must contain identical item IDs")
    gold_groups: dict[str, set[str]] = {}
    pred_groups: dict[str, set[str]] = {}
    for item_id in gold_by_id:
        gold_groups.setdefault(gold_by_id[item_id], set()).add(item_id)
        pred_groups.setdefault(pred_by_id[item_id], set()).add(item_id)

    per_item: list[tuple[float, float]] = []
    for item_id in sorted(gold_by_id):
        g = gold_groups[gold_by_id[item_id]]
        p = pred_groups[pred_by_id[item_id]]
        inter = len(g & p)
        per_item.append((inter / len(p), inter / len(g)))
    return per_item


def bcubed_metrics(gold_by_id: dict[str, str], pred_by_id: dict[str, str]) -> dict:
    """Compute exact item-level B-Cubed Precision, Recall, and F1."""
    per_item = _per_item_bcubed(gold_by_id, pred_by_id)
    if not per_item:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    precision = sum(p for p, _ in per_item) / len(per_item)
    recall = sum(r for _, r in per_item) / len(per_item)
    return {
        "precision": precision,
        "recall": recall,
        "f1": _f1(precision, recall),
    }


def _pair_counts(gold_by_id: dict[str, str], pred_by_id: dict[str, str]) -> tuple[int, int, int, int]:
    if set(gold_by_id.keys()) != set(pred_by_id.keys()):
        raise ValueError("gold_by_id and pred_by_id must contain identical item IDs")
    ids = sorted(gold_by_id)
    tp = fp = fn = tn = 0
    for i in range(len(ids)):
        id_a = ids[i]
        ga = gold_by_id[id_a]
        pa = pred_by_id[id_a]
        for j in range(i + 1, len(ids)):
            id_b = ids[j]
            same_gold = ga == gold_by_id[id_b]
            same_pred = pa == pred_by_id[id_b]
            if same_gold and same_pred:
                tp += 1
            elif not same_gold and same_pred:
                fp += 1
            elif same_gold and not same_pred:
                fn += 1
            else:
                tn += 1
    return tp, fp, fn, tn


def pairwise_metrics(gold_by_id: dict[str, str], pred_by_id: dict[str, str]) -> dict:
    """Compute exact pairwise TP/FP/FN/TN and Precision/Recall/F1."""
    tp, fp, fn, tn = _pair_counts(gold_by_id, pred_by_id)
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "positive_pairs": tp + fn,
        "predicted_positive_pairs": tp + fp,
        "precision": precision,
        "recall": recall,
        "f1": _f1(precision, recall),
    }


def _sample_poisson_knuth(lam: float, rng: random.Random) -> int:
    if lam <= 0.0:
        return 0
    limit = math.exp(-lam)
    k = 0
    prod = 1.0
    while True:
        k += 1
        prod *= rng.random()
        if prod <= limit:
            return k - 1


def _sample_multinomial(n: int, counts: tuple[int, int, int, int], rng: random.Random) -> tuple[int, int, int, int]:
    total = sum(counts)
    if total == 0:
        return (0, 0, 0, 0)
    # Binomial cascade avoids allocating O(N^2) pair lists for large datasets.
    remaining_n = n
    remaining_total = total
    drawn: list[int] = []
    for c in counts[:-1]:
        if remaining_n == 0 or c == 0:
            drawn.append(0)
        elif c == remaining_total:
            drawn.append(remaining_n)
            remaining_n = 0
        else:
            p = c / remaining_total
            if remaining_n <= 200:
                k = sum(1 for _ in range(remaining_n) if rng.random() < p)
            else:
                lam = remaining_n * p
                comp_lam = remaining_n * (1.0 - p)
                if lam < 25.0:
                    k = min(remaining_n, _sample_poisson_knuth(lam, rng))
                elif comp_lam < 25.0:
                    k = max(0, remaining_n - min(remaining_n, _sample_poisson_knuth(comp_lam, rng)))
                else:
                    k = int(max(0, min(remaining_n, round(rng.gauss(lam, math.sqrt(lam * (1.0 - p)))))))
            drawn.append(k)
            remaining_n -= k
        remaining_total -= c
    drawn.append(remaining_n)
    return (drawn[0], drawn[1], drawn[2], drawn[3])


def bootstrap_clustering_ci(
    gold_by_id: dict[str, str],
    pred_by_id: dict[str, str],
    *,
    n_resamples: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict:
    """Compute deterministic percentile bootstrap CIs for B-Cubed and Pairwise metrics.

    - B-Cubed resamples the N per-article (precision_i, recall_i) pairs with replacement
      to avoid inflating duplicate self-pairs.
    - Pairwise resamples the C(N, 2) pair outcomes (tp, fp, fn, tn) with replacement.
    """
    if n_resamples < 1:
        raise ValueError("n_resamples must be >= 1")
    lo_q = alpha / 2.0
    hi_q = 1.0 - alpha / 2.0
    rng = random.Random(seed)

    per_item = _per_item_bcubed(gold_by_id, pred_by_id)
    n_items = len(per_item)
    bc_p: list[float] = []
    bc_r: list[float] = []
    bc_f1: list[float] = []

    if n_items == 0:
        bc_p = bc_r = bc_f1 = [0.0]
    else:
        for _ in range(n_resamples):
            sp = sr = 0.0
            for _ in range(n_items):
                p_i, r_i = per_item[rng.randrange(n_items)]
                sp += p_i
                sr += r_i
            p_val = sp / n_items
            r_val = sr / n_items
            bc_p.append(p_val)
            bc_r.append(r_val)
            bc_f1.append(_f1(p_val, r_val))

    counts = _pair_counts(gold_by_id, pred_by_id)
    total_pairs = sum(counts)
    pw_p: list[float] = []
    pw_r: list[float] = []
    pw_f1: list[float] = []
    if total_pairs == 0:
        pw_p = pw_r = pw_f1 = [0.0]
    else:
        for _ in range(n_resamples):
            tp, fp, fn, _ = _sample_multinomial(total_pairs, counts, rng)
            p_val = _ratio(tp, tp + fp)
            r_val = _ratio(tp, tp + fn)
            pw_p.append(p_val)
            pw_r.append(r_val)
            pw_f1.append(_f1(p_val, r_val))

    def _bounds(vals: list[float]) -> list[float]:
        s = sorted(vals)
        return [round(_percentile(s, lo_q), 6), round(_percentile(s, hi_q), 6)]

    return {
        "bcubed": {
            "precision": _bounds(bc_p),
            "recall": _bounds(bc_r),
            "f1": _bounds(bc_f1),
        },
        "pairwise": {
            "precision": _bounds(pw_p),
            "recall": _bounds(pw_r),
            "f1": _bounds(pw_f1),
        },
        "n_resamples": n_resamples,
        "seed": seed,
        "alpha": alpha,
    }


def cohens_kappa(labels_a: list, labels_b: list) -> float:
    """Compute Cohen's kappa for intra-annotator consistency checks."""
    if len(labels_a) != len(labels_b):
        raise ValueError("Label sequences must have identical lengths")
    n = len(labels_a)
    if n == 0:
        return 0.0
    observed = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    counts_a = Counter(labels_a)
    counts_b = Counter(labels_b)
    categories = set(counts_a) | set(counts_b)
    expected = sum((counts_a[c] / n) * (counts_b[c] / n) for c in categories)
    if expected >= 1.0:
        return 1.0 if observed >= 1.0 else 0.0
    return (observed - expected) / (1.0 - expected)


def _clusters_to_pred_map(clusters: list[dict], articles: list[dict]) -> dict[str, str]:
    id_by_url = {a["url"]: _article_key(a) for a in articles}
    pred_by_id: dict[str, str] = {}
    for cluster in clusters:
        cid = cluster["event_id"]
        for url in cluster["article_urls"]:
            if url in id_by_url:
                pred_by_id[id_by_url[url]] = cid
    return pred_by_id


def _article_key(article: dict) -> str:
    art_id = article.get("article_id")
    if isinstance(art_id, str) and art_id.strip():
        return art_id.strip()
    return str(article["url"])


def _normalize_eval_articles(articles: list[dict], registry: list[dict]) -> list[dict]:
    """Strip stale cache `tickers` and recompute deterministically via tickers.tag_article."""
    normalized: list[dict] = []
    for raw in articles:
        item = {k: v for k, v in raw.items() if k != "tickers"}
        recomputed = tickers.tag_article(
            {
                "title": item.get("title", ""),
                "market": item.get("market", ""),
                "summary": item.get("summary"),
            },
            registry,
        )
        item["tickers_recomputed"] = recomputed
        normalized.append(item)
    return normalized


def _classify_positive_pair(a: dict, b: dict) -> str:
    pub_a = (a.get("publisher") or "").strip().casefold()
    pub_b = (b.get("publisher") or "").strip().casefold()
    if pub_a and pub_b and pub_a != pub_b:
        return "cross_publisher_same_event"
    bucket_a = str(a.get("sample_bucket") or "").strip().lower()
    bucket_b = str(b.get("sample_bucket") or "").strip().lower()
    if bucket_a == "same_publisher_duplicate" or bucket_b == "same_publisher_duplicate":
        return "same_publisher_duplicate"
    return "same_publisher_other"


def slice_positive_pair_metrics(
    articles: list[dict],
    pred_by_id: dict[str, str],
    *,
    ticker_window_hours: float = 36.0,
    market_window_hours: float = 18.0,
) -> dict:
    """Partition gold positive pairs into duplicate vs cross-publisher vs other slices."""
    slices = {
        "same_publisher_duplicate": {"tp": 0, "total": 0, "blocking_passed": 0},
        "cross_publisher_same_event": {"tp": 0, "total": 0, "blocking_passed": 0},
        "same_publisher_other": {"tp": 0, "total": 0, "blocking_passed": 0},
    }
    ordered = sorted(articles, key=_article_key)
    for i in range(len(ordered)):
        a = ordered[i]
        ka = _article_key(a)
        for j in range(i + 1, len(ordered)):
            b = ordered[j]
            if a["gold_event_id"] != b["gold_event_id"]:
                continue
            kb = _article_key(b)
            name = _classify_positive_pair(a, b)
            entry = slices[name]
            entry["total"] += 1
            if pred_by_id[ka] == pred_by_id[kb]:
                entry["tp"] += 1
            if events.passes_blocking(
                a, b, ticker_window_hours=ticker_window_hours, market_window_hours=market_window_hours
            ):
                entry["blocking_passed"] += 1

    out: dict[str, dict] = {}
    for name, entry in slices.items():
        out[name] = {
            "tp": entry["tp"],
            "total": entry["total"],
            "recall": _ratio(entry["tp"], entry["total"]),
            "blocking_passed": entry["blocking_passed"],
            "blocking_recall": _ratio(entry["blocking_passed"], entry["total"]),
        }
    return out


def ticker_diagnostics(articles: list[dict], registry: list[dict]) -> dict:
    """Tier 1 diagnostics: recomputed ticker coverage and optional P/R/F1 vs gold_tickers."""
    total = len(articles)
    tagged_total = 0
    by_market: dict[str, dict[str, int]] = {}
    gold_present = False
    tp = fp = fn = 0

    for art in articles:
        mkt = (art.get("market") or "unknown").strip().lower()
        pred = set(
            tickers.tag_article(
                {"title": art.get("title", ""), "market": mkt, "summary": art.get("summary")},
                registry,
            )
        )
        m_entry = by_market.setdefault(mkt, {"tagged": 0, "total": 0})
        m_entry["total"] += 1
        if pred:
            tagged_total += 1
            m_entry["tagged"] += 1
        if isinstance(art.get("gold_tickers"), list):
            gold_present = True
            gold = {str(t) for t in art["gold_tickers"]}
            tp += len(pred & gold)
            fp += len(pred - gold)
            fn += len(gold - pred)

    result: dict = {
        "tickers_version": tickers.TICKERS_VERSION,
        "coverage": {
            "numerator": tagged_total,
            "denominator": total,
            "rate": _ratio(tagged_total, total),
        },
        "by_market": {
            mkt: {
                "numerator": vals["tagged"],
                "denominator": vals["total"],
                "rate": _ratio(vals["tagged"], vals["total"]),
            }
            for mkt, vals in sorted(by_market.items())
        },
    }
    if gold_present:
        precision = _ratio(tp, tp + fp)
        recall = _ratio(tp, tp + fn)
        result["quality"] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
            "f1": _f1(precision, recall),
        }
    else:
        result["quality"] = None
    return result


def dataset_summary(
    articles: list[dict],
    *,
    min_positive_pairs: int = DEFAULT_MIN_POSITIVE_PAIRS,
) -> dict:
    event_counts = Counter(a["gold_event_id"] for a in articles)
    positive_pairs = sum(c * (c - 1) // 2 for c in event_counts.values() if c >= 2)
    multi_events = sum(1 for c in event_counts.values() if c >= 2)
    mp_counts = Counter(f"{(a.get('market') or '').lower()}:{a.get('publisher') or ''}" for a in articles)
    return {
        "article_count": len(articles),
        "gold_event_count": len(event_counts),
        "multi_article_event_count": multi_events,
        "positive_pairs": positive_pairs,
        "market_publisher_counts": dict(sorted(mp_counts.items())),
        "min_positive_pairs_threshold": min_positive_pairs,
        "thin_sample_warning": positive_pairs < min_positive_pairs,
    }


def evaluate_hard_negatives(
    articles: list[dict],
    pred_by_id: dict[str, str],
    hard_negative_pairs: list[dict],
) -> dict:
    """Evaluate a separate list of hard negative pairs (False Merge Rate)."""
    by_id = {_article_key(a): a for a in articles}
    by_url = {a["url"]: a for a in articles}

    def _resolve(pair: dict, side: str) -> str | None:
        art_id = pair.get(f"article_{side}_id")
        if isinstance(art_id, str) and art_id in by_id:
            return art_id
        url = pair.get(f"url_{side}")
        if isinstance(url, str) and url in by_url:
            return _article_key(by_url[url])
        return None

    evaluated = 0
    false_merges = 0
    skipped = 0
    by_category: dict[str, dict[str, int]] = {}
    merged_pairs: list[dict] = []

    for pair in hard_negative_pairs:
        ka = _resolve(pair, "a")
        kb = _resolve(pair, "b")
        if ka is None or kb is None or ka == kb:
            skipped += 1
            continue
        evaluated += 1
        cat = str(pair.get("category") or "uncategorized")
        cat_entry = by_category.setdefault(cat, {"false_merges": 0, "total": 0})
        cat_entry["total"] += 1
        if pred_by_id.get(ka) == pred_by_id.get(kb):
            false_merges += 1
            cat_entry["false_merges"] += 1
            merged_pairs.append(
                {
                    "pair": (ka, kb),
                    "category": cat,
                    "reason": pair.get("reason", ""),
                }
            )

    return {
        "false_merges": false_merges,
        "total_pairs": evaluated,
        "skipped_pairs": skipped,
        "false_merge_rate": _ratio(false_merges, evaluated),
        "by_category": {
            cat: {
                "false_merges": vals["false_merges"],
                "total": vals["total"],
                "false_merge_rate": _ratio(vals["false_merges"], vals["total"]),
            }
            for cat, vals in sorted(by_category.items())
        },
        "merged_pairs": merged_pairs,
    }


def check_split_leakage(
    dev_articles: list[dict],
    holdout_articles: list[dict],
    *,
    embargo_hours: float = DEFAULT_EMBARGO_HOURS,
) -> dict:
    """Audit Dev vs Hold-out for overlapping event_ids/URLs and embargo gap."""
    dev_events = {a["gold_event_id"] for a in dev_articles}
    holdout_events = {a["gold_event_id"] for a in holdout_articles}
    overlapping_events = sorted(dev_events & holdout_events)

    dev_urls = {a["url"] for a in dev_articles}
    holdout_urls = {a["url"] for a in holdout_articles}
    overlapping_urls = sorted(dev_urls & holdout_urls)

    embargo_gap_hours: float | None = None
    embargo_ok = True
    if dev_articles and holdout_articles:
        max_dev = max(events.parse_timestamp(a["published_at"]) for a in dev_articles)
        min_hold = min(events.parse_timestamp(a["published_at"]) for a in holdout_articles)
        embargo_gap_hours = round((min_hold - max_dev).total_seconds() / 3600.0, 4)
        embargo_ok = embargo_gap_hours >= embargo_hours

    clean = not overlapping_events and not overlapping_urls and embargo_ok
    return {
        "clean": clean,
        "overlapping_event_ids": overlapping_events,
        "overlapping_event_count": len(overlapping_events),
        "overlapping_urls": overlapping_urls,
        "overlapping_url_count": len(overlapping_urls),
        "embargo_hours_required": embargo_hours,
        "embargo_gap_hours": embargo_gap_hours,
        "embargo_ok": embargo_ok,
    }


def filter_leaky_holdout(
    dev_articles: list[dict],
    holdout_articles: list[dict],
) -> tuple[list[dict], dict]:
    """Drop all Hold-out articles sharing a gold_event_id or URL with Dev."""
    dev_events = {a["gold_event_id"] for a in dev_articles}
    dev_urls = {a["url"] for a in dev_articles}

    clean: list[dict] = []
    dropped_event_ids: set[str] = set()
    dropped_urls: list[str] = []
    for art in holdout_articles:
        ev_id = art["gold_event_id"]
        url = art["url"]
        if ev_id in dev_events or url in dev_urls:
            dropped_event_ids.add(ev_id)
            dropped_urls.append(url)
        else:
            clean.append(art)

    stats = {
        "dropped_articles_count": len(dropped_urls),
        "dropped_events_count": len(dropped_event_ids),
        "dropped_event_ids": sorted(dropped_event_ids),
        "dropped_urls": sorted(dropped_urls),
    }
    return clean, stats


def _pair_diagnostics(
    articles: list[dict],
    pred_by_id: dict[str, str],
    *,
    ticker_window_hours: float = 36.0,
    market_window_hours: float = 18.0,
    registry: list[dict] | None = None,
) -> dict:
    """Compute Blocking Recall and FN/FP diagnostics synchronized with blocking window config."""
    ordered = sorted(articles, key=_article_key)
    pos_total = pos_blocked_pass = 0
    false_negatives: list[dict] = []
    false_positives: list[dict] = []

    for i in range(len(ordered)):
        a = ordered[i]
        ka = _article_key(a)
        for j in range(i + 1, len(ordered)):
            b = ordered[j]
            kb = _article_key(b)
            same_gold = a["gold_event_id"] == b["gold_event_id"]
            same_pred = pred_by_id[ka] == pred_by_id[kb]
            blocked_ok = events.passes_blocking(
                a,
                b,
                ticker_window_hours=ticker_window_hours,
                market_window_hours=market_window_hours,
            )
            if same_gold:
                pos_total += 1
                if blocked_ok:
                    pos_blocked_pass += 1
                if not same_pred:
                    sim = events.pair_similarity(a, b, registry=registry)
                    delta_h = abs(
                        (events.parse_timestamp(a["published_at"]) - events.parse_timestamp(b["published_at"])).total_seconds()
                    ) / 3600.0
                    if not blocked_ok:
                        cause = "blocked_by_time_or_ticker"
                    elif sim["date_conflict"]:
                        cause = "date_conflict_guard"
                    else:
                        cause = "title_vocab_mismatch"
                    false_negatives.append(
                        {
                            "pair": (ka, kb),
                            "titles": (a["title"], b["title"]),
                            "publishers": (a["publisher"], b["publisher"]),
                            "tickers": (events.get_article_tickers(a), events.get_article_tickers(b)),
                            "delta_hours": round(delta_h, 2),
                            "passed_blocking": blocked_ok,
                            "char_sim": round(sim["char_3gram_cosine"], 4),
                            "word_sim": round(sim["masked_word_cosine"], 4),
                            "score": round(sim["score"], 4),
                            "date_conflict": sim["date_conflict"],
                            "same_gold": True,
                            "same_pred": False,
                            "cause": cause,
                        }
                    )
            elif same_pred:
                sim = events.pair_similarity(a, b, registry=registry)
                delta_h = abs(
                    (events.parse_timestamp(a["published_at"]) - events.parse_timestamp(b["published_at"])).total_seconds()
                ) / 3600.0
                false_positives.append(
                    {
                        "pair": (ka, kb),
                        "titles": (a["title"], b["title"]),
                        "publishers": (a["publisher"], b["publisher"]),
                        "tickers": (events.get_article_tickers(a), events.get_article_tickers(b)),
                        "delta_hours": round(delta_h, 2),
                        "passed_blocking": blocked_ok,
                        "char_sim": round(sim["char_3gram_cosine"], 4),
                        "word_sim": round(sim["masked_word_cosine"], 4),
                        "score": round(sim["score"], 4),
                        "date_conflict": sim["date_conflict"],
                        "same_gold": False,
                        "same_pred": True,
                        "cause": "false_merge",
                    }
                )

    return {
        "blocking_passed": pos_blocked_pass,
        "blocking_total": pos_total,
        "blocking_recall": _ratio(pos_blocked_pass, pos_total),
        "false_negatives": false_negatives,
        "false_positives": false_positives,
    }


def evaluate_all_systems(
    articles: list[dict],
    *,
    hard_negative_pairs: list[dict] | None = None,
    threshold: float = 0.45,
    typo_char_threshold: float = 0.85,
    multi_ticker_threshold: float = 0.60,
    ticker_window_hours: float = 36.0,
    market_window_hours: float = 18.0,
    duplicate_window_minutes: float = 120.0,
    linkage: str = "complete",
    n_resamples: int = 1000,
    seed: int = 42,
    min_positive_pairs: int = DEFAULT_MIN_POSITIVE_PAIRS,
    registry: list[dict] | None = None,
) -> dict:
    """Run All-singleton, Exact-match, and Lexical clustering on identical normalized inputs."""
    active_registry = registry if registry is not None else tickers.load_registry()
    norm_articles = _normalize_eval_articles(articles, active_registry)
    gold_by_id = {_article_key(a): a["gold_event_id"] for a in norm_articles}

    tier1 = ticker_diagnostics(norm_articles, active_registry)
    summary = dataset_summary(norm_articles, min_positive_pairs=min_positive_pairs)

    system_clusters = {
        "all_singleton": events.all_singleton_clusters(norm_articles),
        "exact_match": events.exact_match_clusters(norm_articles),
        "lexical": events.cluster_articles(
            norm_articles,
            threshold=threshold,
            typo_char_threshold=typo_char_threshold,
            multi_ticker_threshold=multi_ticker_threshold,
            ticker_window_hours=ticker_window_hours,
            market_window_hours=market_window_hours,
            duplicate_window_minutes=duplicate_window_minutes,
            linkage=linkage,
            registry=active_registry,
        ),
    }

    systems_report: dict[str, dict] = {}
    for sys_name, clusters in system_clusters.items():
        pred_by_id = _clusters_to_pred_map(clusters, norm_articles)
        bc = bcubed_metrics(gold_by_id, pred_by_id)
        pw = pairwise_metrics(gold_by_id, pred_by_id)
        ci = bootstrap_clustering_ci(
            gold_by_id, pred_by_id, n_resamples=n_resamples, seed=seed
        )
        slices = slice_positive_pair_metrics(
            norm_articles,
            pred_by_id,
            ticker_window_hours=ticker_window_hours,
            market_window_hours=market_window_hours,
        )
        diag = _pair_diagnostics(
            norm_articles,
            pred_by_id,
            ticker_window_hours=ticker_window_hours,
            market_window_hours=market_window_hours,
            registry=active_registry,
        )
        fn_causes = Counter(item["cause"] for item in diag["false_negatives"])
        total_fn = len(diag["false_negatives"])

        sys_entry: dict = {
            "cluster_count": len(clusters),
            "bcubed": bc,
            "pairwise": pw,
            "bootstrap_ci_95": ci,
            "positive_slices": slices,
            "blocking_recall": {
                "numerator": diag["blocking_passed"],
                "denominator": diag["blocking_total"],
                "rate": diag["blocking_recall"],
            },
            "fn_causes": dict(sorted(fn_causes.items())),
            "paraphrase_fn_share": {
                "numerator": fn_causes.get("title_vocab_mismatch", 0),
                "denominator": total_fn,
                "rate": _ratio(fn_causes.get("title_vocab_mismatch", 0), total_fn),
            },
            "false_negatives": diag["false_negatives"],
            "false_positives": diag["false_positives"],
        }
        if hard_negative_pairs is not None:
            sys_entry["hard_negatives"] = evaluate_hard_negatives(
                norm_articles, pred_by_id, hard_negative_pairs
            )
        systems_report[sys_name] = sys_entry

    return {
        "dataset_summary": summary,
        "tier1_tickers": tier1,
        "config": {
            "threshold": threshold,
            "typo_char_threshold": typo_char_threshold,
            "multi_ticker_threshold": multi_ticker_threshold,
            "ticker_window_hours": ticker_window_hours,
            "market_window_hours": market_window_hours,
            "duplicate_window_minutes": duplicate_window_minutes,
            "linkage": linkage,
            "n_resamples": n_resamples,
            "seed": seed,
        },
        "systems": systems_report,
    }


def _fmt_ci(bounds: list[float]) -> str:
    return f"[{bounds[0]:.3f}, {bounds[1]:.3f}]"


def format_markdown_report(report: dict, *, split_audit: dict | None = None, title: str = "Clustering Evaluation") -> str:
    ds = report["dataset_summary"]
    t1 = report["tier1_tickers"]
    lines = [
        f"# {title}",
        "",
        f"- Articles: **{ds['article_count']}**, Gold events: **{ds['gold_event_count']}** "
        f"(multi-article: **{ds['multi_article_event_count']}**), Positive pairs: **{ds['positive_pairs']}**",
        f"- Market × Publisher: `{ds['market_publisher_counts']}`",
    ]
    if ds["thin_sample_warning"]:
        lines.append(
            f"- **WARNING (thin sample):** positive_pairs={ds['positive_pairs']} < "
            f"{ds['min_positive_pairs_threshold']} — interpret metrics strictly with 95% bootstrap CI."
        )
    lines.append(
        f"- Tier 1 Tickers (`{t1['tickers_version']}`): coverage "
        f"**{t1['coverage']['numerator']}/{t1['coverage']['denominator']} ({t1['coverage']['rate']:.1%})** "
        f"({t1['by_market']})"
    )
    if split_audit is not None:
        lines.append(
            f"- Split leakage check: clean=`{split_audit['clean']}`, "
            f"overlapping_event_ids=`{split_audit['overlapping_event_count']}`, "
            f"overlapping_urls=`{split_audit['overlapping_url_count']}`, "
            f"embargo_gap_hours=`{split_audit['embargo_gap_hours']}` (req >= {split_audit['embargo_hours_required']})"
        )

    lex = report["systems"]["lexical"]
    lines.append(
        f"- Tier 2 Blocking Recall: **{lex['blocking_recall']['numerator']}/{lex['blocking_recall']['denominator']} "
        f"({lex['blocking_recall']['rate']:.1%})**"
    )
    lines.append("")
    lines.append("| System | Clusters | B-Cubed P | B-Cubed R | B-Cubed F1 (95% CI) | Pairwise P | Pairwise R | Pairwise F1 (95% CI) |")
    lines.append("| --- | ---: | ---: | ---: | --- | ---: | ---: | --- |")
    for name in ("all_singleton", "exact_match", "lexical"):
        s = report["systems"][name]
        bc, pw, ci = s["bcubed"], s["pairwise"], s["bootstrap_ci_95"]
        lines.append(
            f"| `{name}` | {s['cluster_count']} | {bc['precision']:.3f} | {bc['recall']:.3f} | "
            f"{bc['f1']:.3f} {_fmt_ci(ci['bcubed']['f1'])} | {pw['precision']:.3f} | {pw['recall']:.3f} | "
            f"{pw['f1']:.3f} {_fmt_ci(ci['pairwise']['f1'])} |"
        )

    lines.append("")
    lines.append("## Positive-Pair Slices (Lexical)")
    lines.append("")
    lines.append("| Slice | TP / Total | Recall | Blocking Recall |")
    lines.append("| --- | ---: | ---: | ---: |")
    for slice_name in ("same_publisher_duplicate", "cross_publisher_same_event", "same_publisher_other"):
        sl = lex["positive_slices"][slice_name]
        lines.append(
            f"| `{slice_name}` | {sl['tp']}/{sl['total']} | {sl['recall']:.1%} | "
            f"{sl['blocking_passed']}/{sl['total']} ({sl['blocking_recall']:.1%}) |"
        )

    pf = lex["paraphrase_fn_share"]
    lines.append("")
    lines.append(
        f"- Embedding Gate diagnostic — `title_vocab_mismatch` share of FN: "
        f"**{pf['numerator']}/{pf['denominator']} ({pf['rate']:.1%})** (gate threshold: `>= 30%` on Dev)"
    )

    if "hard_negatives" in lex:
        hn = lex["hard_negatives"]
        lines.append("")
        lines.append("## Hard Negatives (Evaluated Separately)")
        lines.append(
            f"- Lexical False Merge Rate: **{hn['false_merges']}/{hn['total_pairs']} ({hn['false_merge_rate']:.1%})** "
            f"(skipped={hn['skipped_pairs']})"
        )

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate event clustering with B-Cubed, Pairwise, CI, and anti-leakage checks.")
    parser.add_argument("--input", type=Path, help="Single JSONL dataset to evaluate.")
    parser.add_argument("--dev", type=Path, help="Dev JSONL dataset (paired with --holdout).")
    parser.add_argument("--holdout", type=Path, help="Hold-out JSONL dataset (paired with --dev).")
    parser.add_argument("--hard-negatives", type=Path, default=None, help="Optional separate hard_negatives.jsonl.")
    parser.add_argument("--threshold", type=float, default=0.45)
    parser.add_argument("--typo-char-threshold", type=float, default=0.85)
    parser.add_argument("--multi-ticker-threshold", type=float, default=0.60)
    parser.add_argument("--ticker-window-hours", type=float, default=36.0)
    parser.add_argument("--market-window-hours", type=float, default=18.0)
    parser.add_argument("--linkage", choices=("complete", "average"), default="complete")
    parser.add_argument("--embargo-hours", type=float, default=DEFAULT_EMBARGO_HOURS)
    parser.add_argument("--strict-leakage", action="store_true", help="Exit non-zero if Dev/Hold-out leakage or embargo violation occurs.")
    parser.add_argument("--bootstrap-resamples", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    args = parser.parse_args(argv)

    hn_pairs = events.load_jsonl(args.hard_negatives) if args.hard_negatives else None
    split_audit = None
    if args.dev and args.holdout:
        dev_rows = events.load_jsonl(args.dev)
        holdout_rows = events.load_jsonl(args.holdout)
        split_audit = check_split_leakage(dev_rows, holdout_rows, embargo_hours=args.embargo_hours)
        if args.strict_leakage and not split_audit["clean"]:
            print(json.dumps(split_audit, ensure_ascii=False, indent=2), file=sys.stderr)
            return 2
        eval_rows = holdout_rows
        report_title = f"Clustering Evaluation (Hold-out: {args.holdout})"
    elif args.input:
        eval_rows = events.load_jsonl(args.input)
        report_title = f"Clustering Evaluation ({args.input})"
    else:
        parser.error("Provide --input or both --dev and --holdout")

    report = evaluate_all_systems(
        eval_rows,
        hard_negative_pairs=hn_pairs,
        threshold=args.threshold,
        typo_char_threshold=args.typo_char_threshold,
        multi_ticker_threshold=args.multi_ticker_threshold,
        ticker_window_hours=args.ticker_window_hours,
        market_window_hours=args.market_window_hours,
        linkage=args.linkage,
        n_resamples=args.bootstrap_resamples,
        seed=args.seed,
    )
    if split_audit is not None:
        report["split_audit"] = split_audit

    md = format_markdown_report(report, split_audit=split_audit, title=report_title)
    print(md)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
