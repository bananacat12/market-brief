"""Offline lexical baseline for clustering same-event market-brief articles.

Pure Python standard library implementation (Session 1 / GD1 baseline).
Similarity is computed strictly from article titles to avoid publisher bias
when summary coverage differs across sources.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from unicodedata import category, normalize


DEFAULT_TICKERS_PATH = Path(__file__).with_name("tickers.json")

SERIES_PREFIX_RE = re.compile(
    r"^(?:blog chung khoan|chung khoan my|nhan dinh thi truong)\s*:\s*"
)
THOUSAND_SEP_RE = re.compile(r"\b(\d{1,3}(?:\.\d{3})+)\b")
DECIMAL_COMMA_RE = re.compile(r"(\d),(\d)")
EXPLICIT_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})(?:/\d{2,4})?(?!\d)")
NON_WORD_EXACT_RE = re.compile(r"[^\w]+")

MARKET_AND_INDEX_PHRASES = (
    "chung khoan viet nam",
    "thi truong viet nam",
    "chung khoan my",
    "co phieu my",
    "thi truong my",
    "vn index",
    "hnx index",
    "dow jones",
    "s p 500",
    "wall street",
    "pho wall",
    "nha dau tu",
    "co phieu",
    "chung khoan",
    "thi truong",
    "vn30",
    "hose",
    "hsx",
    "upcom",
    "hnx",
    "nasdaq",
    "nyse",
    "amex",
)

STOPWORDS = frozenset({
    "cua", "va", "la", "cho", "trong", "khi", "tai", "voi", "sau", "truoc",
    "tu", "den", "ve", "ra", "vao", "cac", "mot", "nhung", "duoc", "bi",
    "se", "da", "dang", "con", "lai", "cung", "them", "hon", "nho", "vi",
    "do", "hay", "chua", "gi", "nao", "nhu", "khong", "phai", "can", "van",
    "chi", "diem", "phien", "san", "ma", "co", "nhieu", "vua", "nay", "nhat",
})

_REGISTRY_MASK_CACHE: dict[str, list[re.Pattern[str]]] = {}


def _strip_diacritics_lower(text: str) -> str:
    text = normalize("NFKC", text or "").replace("đ", "d").replace("Đ", "d")
    decomposed = normalize("NFD", text)
    return "".join(ch for ch in decomposed if category(ch) != "Mn").lower()


def normalize_text(text: str) -> str:
    """Normalize Vietnamese headline text for lexical similarity."""
    cleaned = _strip_diacritics_lower(text)
    cleaned = " ".join(cleaned.split())
    cleaned = SERIES_PREFIX_RE.sub("", cleaned)
    cleaned = THOUSAND_SEP_RE.sub(lambda m: m.group(1).replace(".", ""), cleaned)
    cleaned = DECIMAL_COMMA_RE.sub(r"\1.\2", cleaned)
    cleaned = re.sub(r"[^a-z0-9./%\s]", " ", cleaned)
    cleaned = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", cleaned)
    cleaned = re.sub(r"(?<!\d)/|/(?!\d)", " ", cleaned)
    cleaned = re.sub(r"(?<!\d)%", " ", cleaned)
    return " ".join(cleaned.split())


def extract_explicit_dates(text: str) -> set[tuple[int, int]]:
    """Extract validated (day, month) tuples from explicit DD/MM[/YYYY] mentions."""
    cleaned = _strip_diacritics_lower(text)
    dates: set[tuple[int, int]] = set()
    for match in EXPLICIT_DATE_RE.finditer(cleaned):
        day = int(match.group(1))
        month = int(match.group(2))
        if 1 <= day <= 31 and 1 <= month <= 12:
            dates.add((day, month))
    return dates


def _compile_mask_patterns(registry: list[dict] | None = None) -> list[re.Pattern[str]]:
    if registry is None:
        cache_key = str(DEFAULT_TICKERS_PATH.resolve())
        if cache_key in _REGISTRY_MASK_CACHE:
            return _REGISTRY_MASK_CACHE[cache_key]
        entries = (
            json.loads(DEFAULT_TICKERS_PATH.read_text(encoding="utf-8"))
            if DEFAULT_TICKERS_PATH.exists()
            else []
        )
    else:
        cache_key = None
        entries = registry

    phrases = set(MARKET_AND_INDEX_PHRASES)
    for entry in entries:
        for field in ("symbol", "name", "full_name"):
            val = entry.get(field)
            if isinstance(val, str) and val.strip():
                norm = normalize_text(val)
                if norm:
                    phrases.add(norm)
        for list_field in ("aliases", "ambiguous_aliases"):
            values = entry.get(list_field) or []
            if isinstance(values, list):
                for val in values:
                    if isinstance(val, str) and val.strip():
                        norm = normalize_text(val)
                        if norm:
                            phrases.add(norm)

    ordered = sorted(phrases, key=len, reverse=True)
    patterns = [re.compile(rf"(?<!\w){re.escape(p)}(?!\w)") for p in ordered]
    if cache_key is not None:
        _REGISTRY_MASK_CACHE[cache_key] = patterns
    return patterns


def _char_3grams(text: str) -> Counter[str]:
    compact = f" {text} " if text else ""
    if len(compact) < 3:
        return Counter([compact]) if compact.strip() else Counter()
    return Counter(compact[i : i + 3] for i in range(len(compact) - 2))


def _masked_words(text: str, mask_patterns: list[re.Pattern[str]]) -> Counter[str]:
    masked = text
    for pat in mask_patterns:
        masked = pat.sub(" ", masked)
    tokens = [tok for tok in masked.split() if tok not in STOPWORDS]
    return Counter(tokens)


def _cosine_similarity(vec_a: Counter[str], vec_b: Counter[str]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    dot = sum(count * vec_b.get(key, 0) for key, count in vec_a.items())
    if dot == 0:
        return 0.0
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    return dot / (norm_a * norm_b)


def parse_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 timestamp into timezone-aware UTC datetime."""
    raw = (value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_article_tickers(article: dict) -> list[str]:
    """Read normalized ticker keys without mutating the article."""
    for field in ("tickers_recomputed", "tickers"):
        val = article.get(field)
        if isinstance(val, list):
            return sorted({str(t) for t in val if isinstance(t, str) and t})
    return []


def passes_blocking(
    a: dict,
    b: dict,
    ticker_window_hours: float = 36.0,
    market_window_hours: float = 18.0,
) -> bool:
    """Candidate blocking: shared ticker within 36h OR same market within 18h."""
    dt_a = parse_timestamp(a["published_at"])
    dt_b = parse_timestamp(b["published_at"])
    delta_hours = abs((dt_a - dt_b).total_seconds()) / 3600.0

    tickers_a = set(get_article_tickers(a))
    tickers_b = set(get_article_tickers(b))
    if tickers_a and tickers_b and (tickers_a & tickers_b):
        return delta_hours <= ticker_window_hours

    market_a = (a.get("market") or "").strip().lower()
    market_b = (b.get("market") or "").strip().lower()
    if market_a and market_a == market_b:
        return delta_hours <= market_window_hours
    return False


def pair_similarity(a: dict, b: dict, registry: list[dict] | None = None) -> dict:
    """Compute title-only lexical similarity between two articles."""
    title_a = a.get("title") or ""
    title_b = b.get("title") or ""
    norm_a = normalize_text(title_a)
    norm_b = normalize_text(title_b)

    dates_a = extract_explicit_dates(title_a)
    dates_b = extract_explicit_dates(title_b)
    date_conflict = bool(dates_a and dates_b and dates_a.isdisjoint(dates_b))

    mask_patterns = _compile_mask_patterns(registry)
    char_sim = _cosine_similarity(_char_3grams(norm_a), _char_3grams(norm_b))
    word_sim = _cosine_similarity(
        _masked_words(norm_a, mask_patterns),
        _masked_words(norm_b, mask_patterns),
    )
    score = 0.0 if date_conflict else (0.4 * char_sim + 0.6 * word_sim)
    return {
        "char_3gram_cosine": char_sim,
        "masked_word_cosine": word_sim,
        "score": score,
        "date_conflict": date_conflict,
    }


def _sort_key(article: dict) -> tuple[float, str]:
    return (-parse_timestamp(article["published_at"]).timestamp(), str(article["url"]))


def _same_publisher(a: dict, b: dict) -> bool:
    pub_a = (a.get("publisher") or "").strip().casefold()
    pub_b = (b.get("publisher") or "").strip().casefold()
    return bool(pub_a and pub_b and pub_a == pub_b)


def _is_typo_match(a: dict, b: dict, sim: dict, typo_char_threshold: float) -> bool:
    return (
        not sim["date_conflict"]
        and _same_publisher(a, b)
        and sim["char_3gram_cosine"] >= typo_char_threshold
    )


def _rep_priority_key(item: dict) -> tuple[int, float, str]:
    return (
        0 if (isinstance(item.get("summary"), str) and item["summary"].strip()) else 1,
        -parse_timestamp(item["published_at"]).timestamp(),
        str(item["url"]),
    )


def _pick_representative(members: list[dict]) -> dict:
    return sorted(members, key=_rep_priority_key)[0]


def _format_cluster(
    members: list[dict],
    typo_char_threshold: float = 0.85,
    duplicate_window_minutes: float = 120.0,
    registry: list[dict] | None = None,
) -> dict:
    ordered_members = sorted(members, key=_sort_key)
    rep_ordered = sorted(ordered_members, key=_rep_priority_key)
    rep = rep_ordered[0]

    kept_by_pub: dict[str, list[dict]] = {}
    duplicate_urls: list[str] = []
    for item in rep_ordered:
        pub_key = (item.get("publisher") or "").strip().casefold()
        item_dt = parse_timestamp(item["published_at"])
        is_dup = False
        if pub_key:
            for anchor in kept_by_pub.get(pub_key, ()):
                delta_minutes = abs((item_dt - parse_timestamp(anchor["published_at"])).total_seconds()) / 60.0
                if delta_minutes <= duplicate_window_minutes:
                    sim = pair_similarity(item, anchor, registry=registry)
                    if _is_typo_match(item, anchor, sim, typo_char_threshold):
                        is_dup = True
                        break
        if is_dup:
            duplicate_urls.append(item["url"])
        else:
            kept_by_pub.setdefault(pub_key, []).append(item)

    times = [parse_timestamp(item["published_at"]) for item in ordered_members]
    first_dt = min(times)
    latest_dt = max(times)
    article_urls = sorted(item["url"] for item in ordered_members)
    unique_publishers = {
        (item.get("publisher") or "").strip()
        for item in ordered_members
        if (item.get("publisher") or "").strip()
    }
    article_count = len(article_urls)
    publisher_count = len(unique_publishers)
    source_count = publisher_count if unique_publishers else (article_count - len(duplicate_urls))

    ticker_counts: Counter[str] = Counter()
    primary_set: set[str] = set()
    mentioned_set: set[str] = set()
    for item in ordered_members:
        tks = get_article_tickers(item)
        for tk in tks:
            ticker_counts[tk] += 1
        if len(tks) <= 3:
            primary_set.update(tks)
        else:
            mentioned_set.update(tks)

    majority = len(ordered_members) / 2.0
    for tk, count in ticker_counts.items():
        if count > majority:
            primary_set.add(tk)
    mentioned_set -= primary_set

    market = (rep.get("market") or "xx").strip().lower()
    digest = hashlib.sha1("\n".join(article_urls).encode("utf-8")).hexdigest()[:8]
    event_id = f"evt-{market}-{first_dt:%Y%m%d}-{digest}"

    return {
        "event_id": event_id,
        "market": market,
        "primary_tickers": sorted(primary_set),
        "mentioned_tickers": sorted(mentioned_set),
        "representative_url": rep["url"],
        "article_urls": article_urls,
        "duplicate_urls": sorted(duplicate_urls),
        "first_published_at": first_dt.isoformat(),
        "latest_published_at": latest_dt.isoformat(),
        "article_count": article_count,
        "publisher_count": publisher_count,
        "source_count": source_count,
        "articles": ordered_members,
    }


def cluster_articles(
    articles: list[dict],
    threshold: float = 0.45,
    typo_char_threshold: float = 0.85,
    multi_ticker_threshold: float = 0.60,
    ticker_window_hours: float = 36.0,
    market_window_hours: float = 18.0,
    ticker_max_span_hours: float = 48.0,
    market_max_span_hours: float = 24.0,
    duplicate_window_minutes: float = 120.0,
    linkage: str = "complete",
    registry: list[dict] | None = None,
) -> list[dict]:
    """Deterministic agglomerative clustering (complete/average linkage) with span cap."""
    if linkage not in ("complete", "average"):
        raise ValueError(f"Unsupported linkage: {linkage}")

    sorted_articles = sorted(articles, key=_sort_key)
    n = len(sorted_articles)
    timestamps = [parse_timestamp(a["published_at"]).timestamp() for a in sorted_articles]
    ticker_sets = [set(get_article_tickers(a)) for a in sorted_articles]

    pair_blocked: dict[tuple[int, int], bool] = {}
    pair_sims: dict[tuple[int, int], dict] = {}
    for i in range(n):
        for j in range(i + 1, n):
            pair_blocked[(i, j)] = passes_blocking(
                sorted_articles[i],
                sorted_articles[j],
                ticker_window_hours=ticker_window_hours,
                market_window_hours=market_window_hours,
            )
            pair_sims[(i, j)] = pair_similarity(
                sorted_articles[i], sorted_articles[j], registry=registry
            )

    groups: list[list[int]] = [[idx] for idx in range(n)]

    while len(groups) > 1:
        best_pair: tuple[int, int] | None = None
        best_key: tuple[float, float, tuple[str, ...]] | None = None

        for g1 in range(len(groups)):
            group_a = groups[g1]
            for g2 in range(g1 + 1, len(groups)):
                group_b = groups[g2]
                merged = group_a + group_b
                merged_ts = [timestamps[i] for i in merged]
                span_hours = (max(merged_ts) - min(merged_ts)) / 3600.0
                shared_ticker = bool(set.intersection(*(ticker_sets[i] for i in merged)))
                max_span = ticker_max_span_hours if shared_ticker else market_max_span_hours
                if span_hours > max_span:
                    continue

                valid = True
                all_typo = True
                rank_scores: list[float] = []
                for idx_a in group_a:
                    for idx_b in group_b:
                        key_ij = (idx_a, idx_b) if idx_a < idx_b else (idx_b, idx_a)
                        if not pair_blocked[key_ij]:
                            valid = False
                            break
                        sim = pair_sims[key_ij]
                        if sim["date_conflict"]:
                            valid = False
                            break
                        typo_ok = _is_typo_match(
                            sorted_articles[idx_a],
                            sorted_articles[idx_b],
                            sim,
                            typo_char_threshold,
                        )
                        if not typo_ok:
                            all_typo = False
                        eff_pair_threshold = (
                            multi_ticker_threshold
                            if (len(ticker_sets[idx_a]) > 3 or len(ticker_sets[idx_b]) > 3)
                            else threshold
                        )
                        if linkage == "complete" and sim["score"] < eff_pair_threshold and not typo_ok:
                            valid = False
                            break
                        rank_scores.append(
                            max(sim["score"], sim["char_3gram_cosine"]) if typo_ok else sim["score"]
                        )
                    if not valid:
                        break

                if not valid or not rank_scores:
                    continue

                if linkage == "complete":
                    merge_score = min(rank_scores)
                else:
                    avg_score = sum(rank_scores) / len(rank_scores)
                    eff_group_threshold = (
                        multi_ticker_threshold
                        if any(len(ticker_sets[i]) > 3 for i in merged)
                        else threshold
                    )
                    if avg_score < eff_group_threshold and not all_typo:
                        continue
                    merge_score = avg_score

                # Higher merge_score wins, then smaller span_hours, then canonical URL tuple ASC.
                cand_score = round(merge_score, 12)
                cand_span = round(span_hours, 9)
                cand_urls = tuple(sorted(sorted_articles[i]["url"] for i in merged))
                cand_key = (cand_score, cand_span, cand_urls)
                if best_key is None or (
                    cand_key[0] > best_key[0]
                    or (
                        cand_key[0] == best_key[0]
                        and (
                            cand_key[1] < best_key[1]
                            or (cand_key[1] == best_key[1] and cand_key[2] < best_key[2])
                        )
                    )
                ):
                    best_key = cand_key
                    best_pair = (g1, g2)

        if best_pair is None:
            break
        g1, g2 = best_pair
        groups[g1] = sorted(groups[g1] + groups[g2])
        del groups[g2]

    clusters = [
        _format_cluster(
            [sorted_articles[i] for i in group],
            typo_char_threshold=typo_char_threshold,
            duplicate_window_minutes=duplicate_window_minutes,
            registry=registry,
        )
        for group in groups
    ]
    return sorted(
        clusters,
        key=lambda c: (-parse_timestamp(c["latest_published_at"]).timestamp(), c["event_id"]),
    )


def all_singleton_clusters(articles: list[dict]) -> list[dict]:
    """Baseline 1: every article in its own cluster."""
    clusters = [_format_cluster([article]) for article in sorted(articles, key=_sort_key)]
    return sorted(
        clusters,
        key=lambda c: (-parse_timestamp(c["latest_published_at"]).timestamp(), c["event_id"]),
    )


def exact_match_clusters(articles: list[dict]) -> list[dict]:
    """Baseline 2: exact canonical URL or normalized title key matching (build.py behavior)."""
    by_url: dict[str, list[dict]] = {}
    by_title: dict[str, list[dict]] = {}
    groups: list[list[dict]] = []

    for article in sorted(articles, key=_sort_key):
        url = article["url"]
        title_key = NON_WORD_EXACT_RE.sub(" ", (article.get("title") or "").casefold()).strip()
        if url in by_url:
            by_url[url].append(article)
        elif title_key and title_key in by_title:
            by_title[title_key].append(article)
        else:
            group = [article]
            groups.append(group)
            by_url[url] = group
            if title_key:
                by_title[title_key] = group

    clusters = [_format_cluster(group) for group in groups]
    return sorted(
        clusters,
        key=lambda c: (-parse_timestamp(c["latest_published_at"]).timestamp(), c["event_id"]),
    )


def _pair_map(clusters: list[dict]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, cluster in enumerate(clusters):
        for url in cluster["article_urls"]:
            mapping[url] = idx
    return mapping


def _ratio(num: int, den: int) -> float:
    return (num / den) if den else 0.0


def evaluate_clusters(articles: list[dict], clusters: list[dict], registry: list[dict] | None = None) -> dict:
    """Compute pairwise P/R/F1, Blocking Recall, and pair-level error diagnostics."""
    gold_by_url = {a["url"]: a["gold_event_id"] for a in articles}
    pred_by_url = _pair_map(clusters)
    ordered = sorted(articles, key=_sort_key)

    tp = fp = fn = tn = 0
    pos_total = pos_blocked_pass = 0
    false_negatives: list[dict] = []
    false_positives: list[dict] = []
    hard_negative_probes: list[dict] = []

    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            a, b = ordered[i], ordered[j]
            same_gold = gold_by_url[a["url"]] == gold_by_url[b["url"]]
            same_pred = pred_by_url[a["url"]] == pred_by_url[b["url"]]
            blocked_ok = passes_blocking(a, b)
            sim = pair_similarity(a, b, registry=registry)
            delta_h = abs(
                (parse_timestamp(a["published_at"]) - parse_timestamp(b["published_at"])).total_seconds()
            ) / 3600.0
            detail = {
                "pair": (a.get("article_id", a["url"]), b.get("article_id", b["url"])),
                "titles": (a["title"], b["title"]),
                "publishers": (a["publisher"], b["publisher"]),
                "tickers": (get_article_tickers(a), get_article_tickers(b)),
                "delta_hours": round(delta_h, 2),
                "passed_blocking": blocked_ok,
                "char_sim": round(sim["char_3gram_cosine"], 4),
                "word_sim": round(sim["masked_word_cosine"], 4),
                "score": round(sim["score"], 4),
                "date_conflict": sim["date_conflict"],
                "same_gold": same_gold,
                "same_pred": same_pred,
            }

            if same_gold:
                pos_total += 1
                if blocked_ok:
                    pos_blocked_pass += 1
                if same_pred:
                    tp += 1
                else:
                    fn += 1
                    if not blocked_ok:
                        detail["cause"] = "blocked_by_time_or_ticker"
                    elif sim["date_conflict"]:
                        detail["cause"] = "date_conflict_guard"
                    else:
                        detail["cause"] = "title_vocab_mismatch"
                    false_negatives.append(detail)
            else:
                if same_pred:
                    fp += 1
                    detail["cause"] = "false_merge"
                    false_positives.append(detail)
                else:
                    tn += 1
                    if blocked_ok or (
                        set(get_article_tickers(a)) & set(get_article_tickers(b))
                    ):
                        hard_negative_probes.append(detail)

    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    hard_negative_probes.sort(key=lambda d: (-d["score"], -d["char_sim"], d["delta_hours"]))

    return {
        "cluster_count": len(clusters),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "blocking_passed": pos_blocked_pass,
        "blocking_total": pos_total,
        "blocking_recall": _ratio(pos_blocked_pass, pos_total),
        "false_negatives": false_negatives,
        "false_positives": false_positives,
        "nearest_negatives": hard_negative_probes[:5],
    }


def load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline lexical event clustering baseline (Session 2).")
    parser.add_argument("--input", required=True, type=Path, help="Path to JSONL evaluation file.")
    parser.add_argument("--threshold", type=float, default=0.45)
    parser.add_argument("--typo-char-threshold", type=float, default=0.85)
    parser.add_argument("--duplicate-window-minutes", type=float, default=120.0)
    parser.add_argument("--linkage", choices=("complete", "average"), default="complete")
    args = parser.parse_args(argv)

    articles = load_jsonl(args.input)
    gold_events = {a["gold_event_id"] for a in articles}
    singletons = all_singleton_clusters(articles)
    exact = exact_match_clusters(articles)
    lexical = cluster_articles(
        articles,
        threshold=args.threshold,
        typo_char_threshold=args.typo_char_threshold,
        duplicate_window_minutes=args.duplicate_window_minutes,
        linkage=args.linkage,
    )

    m_single = evaluate_clusters(articles, singletons)
    m_exact = evaluate_clusters(articles, exact)
    m_lex = evaluate_clusters(articles, lexical)

    print(f"Dataset: {args.input} ({len(articles)} articles, {len(gold_events)} gold events, {m_lex['blocking_total']} positive pairs)")
    print(f"Blocking Recall: {m_lex['blocking_passed']} / {m_lex['blocking_total']} ({m_lex['blocking_recall']:.1%})")
    print()
    print(f"{'System':<20} {'Clusters':>8} {'TP':>4} {'FP':>4} {'FN':>4} {'P':>7} {'R':>7} {'F1':>7}")
    print("-" * 68)
    print(f"{'Gold':<20} {len(gold_events):>8} {m_lex['blocking_total']:>4} {0:>4} {0:>4} {1.0:>7.3f} {1.0:>7.3f} {1.0:>7.3f}")
    for name, metrics in (
        ("All-singleton", m_single),
        ("Exact-match", m_exact),
        ("Lexical baseline", m_lex),
    ):
        print(
            f"{name:<20} {metrics['cluster_count']:>8} {metrics['tp']:>4} {metrics['fp']:>4} "
            f"{metrics['fn']:>4} {metrics['precision']:>7.3f} {metrics['recall']:>7.3f} {metrics['f1']:>7.3f}"
        )

    print("\n--- Merged clusters (size >= 2) ---")
    for cluster in lexical:
        if len(cluster["article_urls"]) >= 2:
            ids = [a.get("article_id", a["url"]) for a in cluster["articles"]]
            print(
                f"  {cluster['event_id']} | article_count={cluster['article_count']} "
                f"| publisher_count={cluster['publisher_count']} | dup={len(cluster['duplicate_urls'])} | {ids}"
            )

    print("\n--- False Negatives (missed same-event pairs) ---")
    if not m_lex["false_negatives"]:
        print("  (none)")
    for item in m_lex["false_negatives"]:
        print(
            f"  [FN] {item['pair'][0]} <-> {item['pair'][1]} | cause={item['cause']} "
            f"| blocked_ok={item['passed_blocking']} | dt={item['delta_hours']}h "
            f"| char={item['char_sim']:.4f} | word={item['word_sim']:.4f} | score={item['score']:.4f}"
        )
        print(f"       A: {item['titles'][0]}")
        print(f"       B: {item['titles'][1]}")

    print("\n--- False Positives (wrongly merged pairs) ---")
    if not m_lex["false_positives"]:
        print("  (none)")
    for item in m_lex["false_positives"]:
        print(
            f"  [FP] {item['pair'][0]} <-> {item['pair'][1]} | blocked_ok={item['passed_blocking']} "
            f"| dt={item['delta_hours']}h | char={item['char_sim']:.4f} | word={item['word_sim']:.4f} | score={item['score']:.4f}"
        )
        print(f"       A: {item['titles'][0]}")
        print(f"       B: {item['titles'][1]}")

    print("\n--- Closest Negative Pairs (monitoring boundary) ---")
    for item in m_lex["nearest_negatives"]:
        print(
            f"  [TN] {item['pair'][0]} <-> {item['pair'][1]} | blocked_ok={item['passed_blocking']} "
            f"| dt={item['delta_hours']}h | char={item['char_sim']:.4f} | word={item['word_sim']:.4f} "
            f"| score={item['score']:.4f} | tickers={item['tickers']}"
        )
        print(f"       A: {item['titles'][0]}")
        print(f"       B: {item['titles'][1]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
