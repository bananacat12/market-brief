"""Offline CPU embedding experiment on Dev 55 (Mốc 2 — GĐ2).

Compares 3 title-only event clustering systems under identical blocking,
date_conflict guard, span caps, and complete linkage from `events.py`:
1. `lexical`: existing baseline (`events.cluster_articles`, threshold=0.45)
2. `embedding_only`: `intfloat/multilingual-e5-small` ONNX FP32 on `"passage: " + title`
3. `hybrid`: `0.5 * lexical_score + 0.5 * embedding_cosine` (with typo shortcut)

Run with isolated `.venv-eval`:
    .\\.venv-eval\\Scripts\\python.exe eval\\exp_embedding_dev.py --probe-only
    .\\.venv-eval\\Scripts\\python.exe eval\\exp_embedding_dev.py
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import platform
import sys
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = Path(__file__).resolve().parent
for _p in (str(REPO_ROOT), str(EVAL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import eval_clustering  # noqa: E402
import events  # noqa: E402
import tickers  # noqa: E402


MODEL_REPO = "intfloat/multilingual-e5-small"
MODEL_FILES = (
    "onnx/model.onnx",
    "onnx/tokenizer.json",
    "config.json",
    "1_Pooling/config.json",
)
DEFAULT_CACHE_DIR = REPO_ROOT / ".venv-eval" / ".model-cache" / "intfloat-multilingual-e5-small"
DEFAULT_DEV_PATH = EVAL_DIR / "dev_55.jsonl"
DEFAULT_HN_PATH = EVAL_DIR / "hard_negatives_dev.jsonl"
DEFAULT_JSON_OUT = EVAL_DIR / "dev_embedding_experiment.json"
DEFAULT_MD_OUT = EVAL_DIR / "dev_embedding_experiment.md"
PASSAGE_PREFIX = "passage: "
HYBRID_LEX_WEIGHT = 0.5
HYBRID_EMB_WEIGHT = 0.5
LEXICAL_THRESHOLD = 0.45
TYPO_CHAR_THRESHOLD = 0.85
MULTI_TICKER_THRESHOLD = 0.60
TICKER_WINDOW_HOURS = 36.0
MARKET_WINDOW_HOURS = 18.0
TICKER_MAX_SPAN_HOURS = 48.0
MARKET_MAX_SPAN_HOURS = 24.0
DUPLICATE_WINDOW_MINUTES = 120.0


def _dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return round(total / (1024 * 1024), 2)


def ensure_model_files(cache_dir: Path) -> dict:
    """Download official ONNX FP32 files for multilingual-e5-small into cache_dir."""
    from huggingface_hub import hf_hub_download

    cache_dir.mkdir(parents=True, exist_ok=True)
    timing_meta_path = cache_dir / "download_timing.json"
    all_present = all((cache_dir / rel).exists() for rel in MODEL_FILES)

    cold_download_s: float | None = None
    downloaded_now = False
    file_sizes_mb: dict[str, float] = {}

    if not all_present:
        t0 = time.perf_counter()
        for rel in MODEL_FILES:
            hf_hub_download(
                repo_id=MODEL_REPO,
                filename=rel,
                local_dir=str(cache_dir),
            )
        cold_download_s = round(time.perf_counter() - t0, 3)
        downloaded_now = True
        for rel in MODEL_FILES:
            file_sizes_mb[rel] = round((cache_dir / rel).stat().st_size / (1024 * 1024), 2)
        timing_meta_path.write_text(
            json.dumps(
                {
                    "repo_id": MODEL_REPO,
                    "files": list(MODEL_FILES),
                    "cold_download_seconds": cold_download_s,
                    "file_sizes_mb": file_sizes_mb,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    else:
        for rel in MODEL_FILES:
            file_sizes_mb[rel] = round((cache_dir / rel).stat().st_size / (1024 * 1024), 2)
        if timing_meta_path.exists():
            meta = json.loads(timing_meta_path.read_text(encoding="utf-8"))
            cold_download_s = meta.get("cold_download_seconds")

    total_model_mb = round(sum(file_sizes_mb.values()), 2)
    return {
        "repo_id": MODEL_REPO,
        "onnx_file": "onnx/model.onnx",
        "precision": "fp32",
        "cache_dir": str(cache_dir.relative_to(REPO_ROOT)),
        "downloaded_now": downloaded_now,
        "cold_download_seconds": cold_download_s,
        "file_sizes_mb": file_sizes_mb,
        "total_model_mb": total_model_mb,
        "model_path": cache_dir / "onnx" / "model.onnx",
        "tokenizer_path": cache_dir / "onnx" / "tokenizer.json",
    }


def load_onnx_encoder(model_path: Path, tokenizer_path: Path):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.enable_truncation(max_length=512)
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")

    sess_opts = ort.SessionOptions()
    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    session = ort.InferenceSession(
        str(model_path),
        sess_options=sess_opts,
        providers=["CPUExecutionProvider"],
    )
    return tokenizer, session


def encode_texts(texts: list[str], tokenizer, session, *, prefix: str = PASSAGE_PREFIX):
    import numpy as np

    prefixed = [f"{prefix}{t}" for t in texts]
    encoded = tokenizer.encode_batch(prefixed)

    input_ids = np.array([e.ids for e in encoded], dtype=np.int64)
    attention_mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
    input_names = {inp.name for inp in session.get_inputs()}

    feeds = {
        "input_ids": input_ids,
        "attention_mask": attention_mask,
    }
    if "token_type_ids" in input_names:
        feeds["token_type_ids"] = np.zeros_like(input_ids, dtype=np.int64)

    outputs = session.run(None, feeds)
    token_embeddings = outputs[0]  # (batch, seq_len, hidden_dim)

    mask_expanded = attention_mask[:, :, None].astype(np.float32)
    summed = np.sum(token_embeddings * mask_expanded, axis=1)
    counts = np.clip(np.sum(mask_expanded, axis=1), a_min=1e-9, a_max=None)
    pooled = summed / counts

    norms = np.linalg.norm(pooled, axis=1, keepdims=True)
    norms = np.clip(norms, a_min=1e-12, a_max=None)
    normalized = (pooled / norms).astype(np.float32)
    if not np.all(np.isfinite(normalized)):
        raise RuntimeError("Non-finite values detected in embedding output")
    return normalized


def benchmark_encoder(model_info: dict, titles: list[str]) -> dict:
    import onnxruntime as ort

    load_times_s: list[float] = []
    tokenizer = None
    session = None
    for _ in range(3):
        t0 = time.perf_counter()
        tokenizer, session = load_onnx_encoder(model_info["model_path"], model_info["tokenizer_path"])
        load_times_s.append(time.perf_counter() - t0)

    input_names = [inp.name for inp in session.get_inputs()]
    output_names = [out.name for out in session.get_outputs()]

    # First-call encode (cold ONNX runtime kernels / allocations)
    t_first = time.perf_counter()
    embeddings = encode_texts(titles, tokenizer, session)
    first_encode_ms = (time.perf_counter() - t_first) * 1000.0

    # Steady-state encode passes (5 repeats)
    steady_ms: list[float] = []
    for _ in range(5):
        t0 = time.perf_counter()
        _ = encode_texts(titles, tokenizer, session)
        steady_ms.append((time.perf_counter() - t0) * 1000.0)

    steady_sorted = sorted(steady_ms)
    mean_steady_ms = sum(steady_ms) / len(steady_ms)
    n_titles = len(titles)
    ms_per_article = mean_steady_ms / n_titles if n_titles else 0.0

    venv_sp = REPO_ROOT / ".venv-eval" / "Lib" / "site-packages"
    if not venv_sp.exists():
        venv_sp = REPO_ROOT / ".venv-eval"

    stats = {
        "repo_id": model_info["repo_id"],
        "onnx_file": model_info["onnx_file"],
        "precision": model_info["precision"],
        "prefix": PASSAGE_PREFIX,
        "embedding_dim": int(embeddings.shape[1]),
        "input_names": input_names,
        "output_names": output_names,
        "model_files_mb": model_info["file_sizes_mb"],
        "total_model_mb": model_info["total_model_mb"],
        "venv_site_packages_mb": _dir_size_mb(venv_sp),
        "cold_download_seconds": model_info["cold_download_seconds"],
        "downloaded_now": model_info["downloaded_now"],
        "warm_load_seconds_runs": [round(x, 3) for x in load_times_s],
        "warm_load_seconds_mean": round(sum(load_times_s) / len(load_times_s), 3),
        "encode_55_first_call_ms": round(first_encode_ms, 2),
        "encode_55_steady_runs_ms": [round(x, 2) for x in steady_ms],
        "encode_55_steady_mean_ms": round(mean_steady_ms, 2),
        "encode_55_steady_median_ms": round(steady_sorted[len(steady_sorted) // 2], 2),
        "encode_ms_per_article": round(ms_per_article, 2),
        "extrapolated_encode_200_ms": round(ms_per_article * 200.0, 2),
        "cpu_metadata": {
            "processor": platform.processor(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "python_version": platform.python_version(),
            "onnxruntime_version": ort.__version__,
            "providers": session.get_providers(),
        },
    }
    return stats, embeddings


def precompute_pairwise_signals(norm_articles: list[dict], embeddings, registry: list[dict]) -> tuple[list[dict], dict[tuple[int, int], dict]]:
    """Sort articles identically to events.py and compute all pairwise signals once."""
    sorted_articles = sorted(norm_articles, key=events._sort_key)
    # Map article_id -> row index in original embeddings array (which was ordered by norm_articles)
    emb_by_url = {art["url"]: embeddings[idx] for idx, art in enumerate(norm_articles)}
    n = len(sorted_articles)
    pair_info: dict[tuple[int, int], dict] = {}

    for i in range(n):
        ea = emb_by_url[sorted_articles[i]["url"]]
        for j in range(i + 1, n):
            a, b = sorted_articles[i], sorted_articles[j]
            eb = emb_by_url[b["url"]]
            blocked_ok = events.passes_blocking(
                a,
                b,
                ticker_window_hours=TICKER_WINDOW_HOURS,
                market_window_hours=MARKET_WINDOW_HOURS,
            )
            sim = events.pair_similarity(a, b, registry=registry)
            emb_cos = float(ea @ eb)
            eff_emb = 0.0 if sim["date_conflict"] else emb_cos
            hybrid = 0.0 if sim["date_conflict"] else (HYBRID_LEX_WEIGHT * sim["score"] + HYBRID_EMB_WEIGHT * emb_cos)
            typo_ok = events._is_typo_match(a, b, sim, TYPO_CHAR_THRESHOLD)
            delta_h = abs(
                (events.parse_timestamp(a["published_at"]) - events.parse_timestamp(b["published_at"])).total_seconds()
            ) / 3600.0
            pair_info[(i, j)] = {
                "passed_blocking": blocked_ok,
                "date_conflict": sim["date_conflict"],
                "char_sim": sim["char_3gram_cosine"],
                "word_sim": sim["masked_word_cosine"],
                "lex_score": sim["score"],
                "emb_cosine": emb_cos,
                "emb_score": eff_emb,
                "hybrid_score": hybrid,
                "typo_ok": typo_ok,
                "delta_hours": round(delta_h, 2),
            }
    return sorted_articles, pair_info


def cluster_with_signals(
    sorted_articles: list[dict],
    pair_info: dict[tuple[int, int], dict],
    *,
    score_key: str,
    threshold: float,
    use_typo_shortcut: bool,
    registry: list[dict],
) -> list[dict]:
    """Complete-linkage clustering reusing exact events.py guards, span caps, and tie-breaking."""
    n = len(sorted_articles)
    timestamps = [events.parse_timestamp(a["published_at"]).timestamp() for a in sorted_articles]
    ticker_sets = [set(events.get_article_tickers(a)) for a in sorted_articles]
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
                max_span = TICKER_MAX_SPAN_HOURS if shared_ticker else MARKET_MAX_SPAN_HOURS
                if span_hours > max_span:
                    continue

                valid = True
                rank_scores: list[float] = []
                for idx_a in group_a:
                    for idx_b in group_b:
                        key_ij = (idx_a, idx_b) if idx_a < idx_b else (idx_b, idx_a)
                        info = pair_info[key_ij]
                        if not info["passed_blocking"] or info["date_conflict"]:
                            valid = False
                            break
                        score_val = info[score_key]
                        typo_ok = use_typo_shortcut and info["typo_ok"]
                        if score_val < threshold and not typo_ok:
                            valid = False
                            break
                        rank_scores.append(
                            max(score_val, info["char_sim"]) if typo_ok else score_val
                        )
                    if not valid:
                        break

                if not valid or not rank_scores:
                    continue

                merge_score = min(rank_scores)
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
        events._format_cluster(
            [sorted_articles[i] for i in group],
            typo_char_threshold=TYPO_CHAR_THRESHOLD,
            duplicate_window_minutes=DUPLICATE_WINDOW_MINUTES,
            registry=registry,
        )
        for group in groups
    ]
    return sorted(
        clusters,
        key=lambda c: (-events.parse_timestamp(c["latest_published_at"]).timestamp(), c["event_id"]),
    )


def evaluate_clusters_full(
    name: str,
    threshold: float,
    clusters: list[dict],
    sorted_articles: list[dict],
    pair_info: dict[tuple[int, int], dict],
    hn_pairs: list[dict],
    *,
    n_resamples: int = 1000,
    seed: int = 42,
) -> dict:
    gold_by_id = {eval_clustering._article_key(a): a["gold_event_id"] for a in sorted_articles}
    pred_by_id = eval_clustering._clusters_to_pred_map(clusters, sorted_articles)
    bc = eval_clustering.bcubed_metrics(gold_by_id, pred_by_id)
    pw = eval_clustering.pairwise_metrics(gold_by_id, pred_by_id)
    ci = eval_clustering.bootstrap_clustering_ci(
        gold_by_id, pred_by_id, n_resamples=n_resamples, seed=seed
    )
    slices = eval_clustering.slice_positive_pair_metrics(
        sorted_articles,
        pred_by_id,
        ticker_window_hours=TICKER_WINDOW_HOURS,
        market_window_hours=MARKET_WINDOW_HOURS,
    )
    hn = eval_clustering.evaluate_hard_negatives(sorted_articles, pred_by_id, hn_pairs)

    false_negatives: list[dict] = []
    false_positives: list[dict] = []
    for i in range(len(sorted_articles)):
        a = sorted_articles[i]
        ka = eval_clustering._article_key(a)
        for j in range(i + 1, len(sorted_articles)):
            b = sorted_articles[j]
            kb = eval_clustering._article_key(b)
            same_gold = a["gold_event_id"] == b["gold_event_id"]
            same_pred = pred_by_id[ka] == pred_by_id[kb]
            info = pair_info[(i, j)]
            if same_gold and not same_pred:
                cause = (
                    "blocked_by_time_or_ticker"
                    if not info["passed_blocking"]
                    else ("date_conflict_guard" if info["date_conflict"] else "score_below_threshold")
                )
                false_negatives.append(
                    {
                        "pair": [ka, kb],
                        "cause": cause,
                        "delta_hours": info["delta_hours"],
                        "lex_score": round(info["lex_score"], 4),
                        "emb_cosine": round(info["emb_cosine"], 4),
                        "hybrid_score": round(info["hybrid_score"], 4),
                        "titles": [a["title"], b["title"]],
                        "publishers": [a["publisher"], b["publisher"]],
                    }
                )
            elif not same_gold and same_pred:
                false_positives.append(
                    {
                        "pair": [ka, kb],
                        "delta_hours": info["delta_hours"],
                        "passed_blocking": info["passed_blocking"],
                        "lex_score": round(info["lex_score"], 4),
                        "emb_cosine": round(info["emb_cosine"], 4),
                        "hybrid_score": round(info["hybrid_score"], 4),
                        "titles": [a["title"], b["title"]],
                        "publishers": [a["publisher"], b["publisher"]],
                    }
                )

    return {
        "system": name,
        "threshold": threshold,
        "cluster_count": len(clusters),
        "bcubed": bc,
        "pairwise": pw,
        "bootstrap_ci_95": ci,
        "positive_slices": slices,
        "hard_negatives": hn,
        "false_negatives": false_negatives,
        "false_positives": false_positives,
    }


def _collect_pair_tables(sorted_articles: list[dict], pair_info: dict[tuple[int, int], dict], hn_pairs: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    idx_by_id = {eval_clustering._article_key(a): idx for idx, a in enumerate(sorted_articles)}
    hn_lookup: dict[tuple[str, str], dict] = {}
    for pair in hn_pairs:
        ka, kb = pair["article_a_id"], pair["article_b_id"]
        hn_lookup[(min(ka, kb), max(ka, kb))] = pair

    positives: list[dict] = []
    hard_neg_scores: list[dict] = []
    all_blocked_negatives: list[dict] = []

    for i in range(len(sorted_articles)):
        a = sorted_articles[i]
        ka = eval_clustering._article_key(a)
        for j in range(i + 1, len(sorted_articles)):
            b = sorted_articles[j]
            kb = eval_clustering._article_key(b)
            info = pair_info[(i, j)]
            row = {
                "pair": [ka, kb],
                "delta_hours": info["delta_hours"],
                "passed_blocking": info["passed_blocking"],
                "date_conflict": info["date_conflict"],
                "char_sim": round(info["char_sim"], 4),
                "word_sim": round(info["word_sim"], 4),
                "lex_score": round(info["lex_score"], 4),
                "emb_cosine": round(info["emb_cosine"], 4),
                "hybrid_score": round(info["hybrid_score"], 4),
                "titles": [a["title"], b["title"]],
                "publishers": [a["publisher"], b["publisher"]],
            }
            if a["gold_event_id"] == b["gold_event_id"]:
                row["slice"] = eval_clustering._classify_positive_pair(a, b)
                positives.append(row)
            else:
                hn_key = (min(ka, kb), max(ka, kb))
                if hn_key in hn_lookup:
                    hn_row = dict(row)
                    hn_row["category"] = hn_lookup[hn_key]["category"]
                    hn_row["reason"] = hn_lookup[hn_key]["reason"]
                    hard_neg_scores.append(hn_row)
                if info["passed_blocking"]:
                    all_blocked_negatives.append(row)

    positives.sort(key=lambda r: (r["slice"], -r["emb_cosine"]))
    hard_neg_scores.sort(key=lambda r: (-r["emb_cosine"], -r["hybrid_score"]))
    all_blocked_negatives.sort(key=lambda r: (-r["emb_cosine"], -r["hybrid_score"]))
    return positives, hard_neg_scores, all_blocked_negatives


def _fmt_ci(bounds: list[float]) -> str:
    return f"[{bounds[0]:.3f}, {bounds[1]:.3f}]"


def _fmt_slice(sl: dict) -> str:
    return f"{sl['tp']}/{sl['total']} ({sl['recall']:.0%})"


def format_markdown_report(result: dict) -> str:
    res = result["resource_benchmark"]
    cpu = res["cpu_metadata"]
    ds = result["dataset_summary"]
    runs = result["runs"]

    lines = [
        "# Thí nghiệm Embedding nhẹ offline trên CPU (`eval/dev_55.jsonl`)",
        "",
        f"**Ngày chạy:** `2026-12-25`  ",
        f"**Model:** `{res['repo_id']}` (`{res['onnx_file']}`, `{res['precision']}`, prefix `\"{res['prefix']}\"`, dim=`{res['embedding_dim']}`)  ",
        f"**Môi trường:** `.venv-eval/` cô lập (`onnxruntime {cpu['onnxruntime_version']}`, providers=`{cpu['providers']}`, không cài PyTorch, không chạm Python hệ thống)  ",
        f"**Dữ liệu:** `eval/dev_55.jsonl` (**{ds['article_count']}** bài, **{ds['gold_event_count']}** sự kiện vàng, **{ds['positive_pairs']}** cặp positive) + `eval/hard_negatives_dev.jsonl` (**16** cặp đánh giá riêng)  ",
        f"**Cảnh báo mẫu mỏng:** `positive_pairs = {ds['positive_pairs']} < 15` — mọi metric chính bắt buộc đọc kèm `95% bootstrap CI`; tuyệt đối không coi điểm Dev là bằng chứng cuối cùng trước khi mở Hold-out.",
        "",
        "## 1. Cấu hình dùng chung (công bằng với `events.py`)",
        "",
        "- Chuẩn hóa đầu vào: recompute `tickers.py` `v2` (giống `eval_clustering.py`).",
        "- Candidate blocking: `events.passes_blocking` (`ticker_window_hours=36.0`, `market_window_hours=18.0`).",
        "- Chặn khác ngày: `date_conflict` guard từ `events.pair_similarity`.",
        "- Liên kết & giới hạn thời gian: `complete` linkage, `ticker_max_span_hours=48.0`, `market_max_span_hours=24.0`, `duplicate_window_minutes=120.0`, `typo_char_threshold=0.85`.",
        "- Đầu vào embedding: **chỉ dùng `title` gốc có dấu** với tiền tố chuẩn `\"passage: \"` (không trộn `summary` để tránh thiên vị VnExpress thiếu tóm tắt).",
        "- Công thức `Hybrid`: `0.5 * lexical_score + 0.5 * embedding_cosine` (giữ `typo_ok` shortcut giống `events.py`). `Embedding-only` dùng thuần `embedding_cosine` (không có `typo_ok` shortcut, không có override `multi_ticker_threshold`).",
        "",
        "## 2. Đo tài nguyên CPU & đánh giá khả thi GitHub Actions (`timeout-minutes: 20`, 0 đồng)",
        "",
        "| Hạng mục | Số đo thực tế |",
        "| --- | --- |",
        f"| Model weights (`onnx/model.onnx`) | **{res['model_files_mb'].get('onnx/model.onnx', 0):.2f} MB** |",
        f"| Tokenizer (`onnx/tokenizer.json`) | **{res['model_files_mb'].get('onnx/tokenizer.json', 0):.2f} MB** |",
        f"| Tổng kích thước model trên đĩa | **{res['total_model_mb']:.2f} MB** |",
        f"| Kích thước `.venv-eval/Lib/site-packages` | **{res['venv_site_packages_mb']:.2f} MB** (nhẹ hơn nhiều so với PyTorch CPU ~0.8–1.5 GB) |",
        f"| Thời gian tải lạnh model (cold download) | **{res['cold_download_seconds']:.3f} s** |" if res["cold_download_seconds"] is not None else "| Thời gian tải lạnh model (cold download) | `n/a` |",
        f"| Thời gian nạp model từ đĩa (mean 3 lần) | **{res['warm_load_seconds_mean']:.3f} s** (`{res['warm_load_seconds_runs']}`) |",
        f"| Encode CPU 55 tiêu đề (lần đầu) | **{res['encode_55_first_call_ms']:.2f} ms** |",
        f"| Encode CPU 55 tiêu đề (ổn định, mean 5 lần) | **{res['encode_55_steady_mean_ms']:.2f} ms** (median `{res['encode_55_steady_median_ms']:.2f} ms`, ~**{res['encode_ms_per_article']:.2f} ms/bài**) |",
        f"| Ngoại suy encode 200 tiêu đề (CPU local) | **~{res['extrapolated_encode_200_ms']:.0f} ms** (~{res['extrapolated_encode_200_ms']/1000:.2f} s) |",
        f"| CPU local | `{cpu['processor']}` (`{cpu['machine']}`, `{cpu['cpu_count']}` logical cores) |",
        "",
        "**Đánh giá tính khả thi với GitHub Actions (`timeout-minutes: 20`, 0 đồng, lịch 30 phút):**",
        f"- **Về runtime CPU:** Hoàn toàn **rất khả thi**. Thời gian nạp model (~`{res['warm_load_seconds_mean']:.1f}s`) + encode 55 bài (`~{res['encode_55_steady_mean_ms']/1000:.2f}s`) chỉ mất vài giây — chiếm **< 1%** ngân sách `20 phút`, và thậm chí nhẹ hơn rất nhiều so với tải/chạy BARTpho-LoRA.",
        f"- **Về tải & cache:** Model FP32 nặng `{res['total_model_mb']:.1f} MB` + dependencies `{res['venv_site_packages_mb']:.1f} MB` có thể lưu trong GitHub Actions Cache (giới hạn 10 GB/repo miễn phí) để tránh tải lại mỗi 30 phút. Ngoài ra còn có bản lượng tử hóa INT8 (~`113 MB`) nếu muốn giảm thêm dung lượng cache/RAM, nhưng cần đo kiểm lại độ chính xác.",
        "- **Về rủi ro kỹ thuật:** Nút thắt không nằm ở tốc độ hay chi phí CPU, mà nằm ở **chất lượng phân biệt ranh giới sự kiện** (xem Mục 3–5 bên dưới).",
        "",
        "## 3. Bảng so sánh tổng thể (`Lexical` vs `Embedding-only` vs `Hybrid`)",
        "",
        "| Hệ thống | Ngưỡng | Cụm | B-Cubed P | B-Cubed R | B-Cubed F1 (95% CI) | Pairwise P | Pairwise R | Pairwise F1 (95% CI) | Same-pub dup | Cross-pub same | HN False Merge |",
        "| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: |",
    ]

    for r in runs:
        bc, pw, ci = r["bcubed"], r["pairwise"], r["bootstrap_ci_95"]
        sl = r["positive_slices"]
        hn = r["hard_negatives"]
        lines.append(
            f"| `{r['system']}` | `{r['threshold']:.2f}` | {r['cluster_count']} | "
            f"{bc['precision']:.3f} | {bc['recall']:.3f} | {bc['f1']:.3f} {_fmt_ci(ci['bcubed']['f1'])} | "
            f"{pw['precision']:.3f} | {pw['recall']:.3f} | {pw['f1']:.3f} {_fmt_ci(ci['pairwise']['f1'])} | "
            f"{_fmt_slice(sl['same_publisher_duplicate'])} | {_fmt_slice(sl['cross_publisher_same_event'])} | "
            f"{hn['false_merges']}/{hn['total_pairs']} ({hn['false_merge_rate']:.1%}) |"
        )

    lines.extend([
        "",
        "*(Lưu ý: Do `45/55` bài là singleton, B-Cubed F1 của `all_singleton` vốn đã là `0.952`. Cần nhìn đồng thời **Pairwise P/R/F1** và **Hard Negatives False Merge Rate** để thấy rõ trade-off.)*",
        "",
        "## 4. Điểm tương đồng chi tiết: 5 cặp Positive & Top cặp Hard Negatives",
        "",
        "### 4.1. Cả 5 cặp Positive (gồm 3 ca FN của `Lexical`)",
        "",
        "| Cặp | Slice | Δt | `lex` | `emb_cos` | `hybrid` | Titles (A / B) |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ])
    for row in result["positive_pairs_scores"]:
        lines.append(
            f"| `{row['pair'][0]}` ↔ `{row['pair'][1]}` | `{row['slice']}` | `{row['delta_hours']}h` | "
            f"`{row['lex_score']:.4f}` | `{row['emb_cosine']:.4f}` | `{row['hybrid_score']:.4f}` | "
            f"{row['titles'][0]} / {row['titles'][1]} |"
        )

    lines.extend([
        "",
        "### 4.2. Top 10 cặp Hard Negatives có `emb_cosine` cao nhất (16 cặp đánh giá riêng)",
        "",
        "| Cặp | Category | Blocked? | Δt | `lex` | `emb_cos` | `hybrid` | Titles (A / B) |",
        "| --- | --- | :---: | ---: | ---: | ---: | ---: | --- |",
    ])
    for row in result["hard_negative_pairs_scores"][:10]:
        lines.append(
            f"| `{row['pair'][0]}` ↔ `{row['pair'][1]}` | `{row['category']}` | "
            f"`{'Y' if row['passed_blocking'] else 'N'}` | `{row['delta_hours']}h` | "
            f"`{row['lex_score']:.4f}` | `{row['emb_cosine']:.4f}` | `{row['hybrid_score']:.4f}` | "
            f"{row['titles'][0]} / {row['titles'][1]} |"
        )

    lines.extend([
        "",
        "## 5. Phân tích lỗi FP mới phát sinh & FN còn lại",
        "",
    ])
    for r in runs:
        if r["system"] == "lexical":
            continue
        lines.append(f"### `{r['system']}` @ `{r['threshold']:.2f}` — FP={len(r['false_positives'])}, FN={len(r['false_negatives'])}, HN={r['hard_negatives']['false_merges']}/{r['hard_negatives']['total_pairs']}")
        if r["false_positives"]:
            for fp in r["false_positives"]:
                lines.append(
                    f"- **[FP]** `{fp['pair'][0]}` ↔ `{fp['pair'][1]}` (`Δt={fp['delta_hours']}h`, `lex={fp['lex_score']:.4f}`, `emb={fp['emb_cosine']:.4f}`, `hyb={fp['hybrid_score']:.4f}`): "
                    f"*{fp['titles'][0]}* / *{fp['titles'][1]}*"
                )
        else:
            lines.append("- **[FP]** Không có.")
        if r["false_negatives"]:
            for fn in r["false_negatives"]:
                lines.append(
                    f"- **[FN]** `{fn['pair'][0]}` ↔ `{fn['pair'][1]}` (`Δt={fn['delta_hours']}h`, `lex={fn['lex_score']:.4f}`, `emb={fn['emb_cosine']:.4f}`, `hyb={fn['hybrid_score']:.4f}`): "
                    f"*{fn['titles'][0]}* / *{fn['titles'][1]}*"
                )
        else:
            lines.append("- **[FN]** Không có.")
        lines.append("")

    # Automated neutral summary of best trade-off vs baseline (factual observations only)
    lex_run = next(r for r in runs if r["system"] == "lexical")
    best_zero_hn = [r for r in runs if r["system"] != "lexical" and r["hard_negatives"]["false_merges"] == 0 and len(r["false_positives"]) == 0]
    best_zero_hn.sort(key=lambda r: (r["pairwise"]["f1"], r["pairwise"]["recall"]), reverse=True)
    lines.append("## 6. Tóm tắt định lượng & nhận định kỹ thuật")
    lines.append("")
    lines.append(
        f"- **Baseline `lexical` @ `{lex_run['threshold']:.2f}`:** Pairwise P=`{lex_run['pairwise']['precision']:.3f}`, R=`{lex_run['pairwise']['recall']:.3f}`, F1=`{lex_run['pairwise']['f1']:.3f}`, FP=`{len(lex_run['false_positives'])}`, HN=`{lex_run['hard_negatives']['false_merges']}/16`."
    )
    if best_zero_hn:
        b = best_zero_hn[0]
        lines.append(
            f"- **Cấu hình embedding/hybrid có FP=0 và HN=0 tốt nhất trên Dev:** `{b['system']}` @ `{b['threshold']:.2f}` → "
            f"Pairwise P=`{b['pairwise']['precision']:.3f}`, R=`{b['pairwise']['recall']:.3f}`, F1=`{b['pairwise']['f1']:.3f}` {_fmt_ci(b['bootstrap_ci_95']['pairwise']['f1'])}, "
            f"Cross-pub=`{_fmt_slice(b['positive_slices']['cross_publisher_same_event'])}`."
        )
    else:
        lines.append(
            "- **Không có cấu hình `embedding_only` hay `hybrid` nào trong sweep đạt đồng thời FP=0 và HN=0 với Recall cao hơn `lexical` mà không dính nhiễu từ các cặp Hard Negatives.**"
        )
    lines.append("- **Lưu ý chống overfitting:** `dev_55.jsonl` chỉ có `5` cặp positive (`3` ca FN do paraphrase tiêu đề `VN-Index`). Mọi kết luận giữ/bỏ embedding **chưa được phép chốt cho production** trước khi xác nhận trên tập Hold-out độc lập (embargo >= 48h).")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline CPU embedding experiment on dev_55.jsonl.")
    parser.add_argument("--dev", type=Path, default=DEFAULT_DEV_PATH)
    parser.add_argument("--hard-negatives", type=Path, default=DEFAULT_HN_PATH)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--emb-thresholds", type=float, nargs="+", default=[0.84, 0.87, 0.90, 0.93])
    parser.add_argument("--hybrid-thresholds", type=float, nargs="+", default=[0.55, 0.60, 0.65, 0.70])
    parser.add_argument("--n-resamples", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--probe-only", action="store_true")
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    args = parser.parse_args(argv)

    registry = tickers.load_registry()
    raw_articles = events.load_jsonl(args.dev)
    hn_pairs = events.load_jsonl(args.hard_negatives)
    norm_articles = eval_clustering._normalize_eval_articles(raw_articles, registry)
    titles = [a["title"] for a in norm_articles]

    model_info = ensure_model_files(args.cache_dir)
    bench, embeddings = benchmark_encoder(model_info, titles)

    # Sanity check: near-duplicate pair vs unrelated pair
    emb_by_id = {norm_articles[i]["article_id"]: embeddings[i] for i in range(len(norm_articles))}
    sim_dup = float(emb_by_id["vn-20261222-05"] @ emb_by_id["vn-20261222-06"])
    sim_unrel = float(emb_by_id["vn-20261223-07"] @ emb_by_id["us-20261217-01"])
    print(f"Model ready: {model_info['total_model_mb']} MB, cold_dl={model_info['cold_download_seconds']}s, warm_load_mean={bench['warm_load_seconds_mean']}s, encode55_steady={bench['encode_55_steady_mean_ms']}ms")
    print(f"Sanity cosine: near-dup (vn-20261222-05 vs 06) = {sim_dup:.4f} | unrelated (vn-20261223-07 vs us-20261217-01) = {sim_unrel:.4f}")
    if sim_dup <= sim_unrel:
        raise RuntimeError(f"Embedding sanity check failed: {sim_dup:.4f} <= {sim_unrel:.4f}")

    sorted_articles, pair_info = precompute_pairwise_signals(norm_articles, embeddings, registry)
    pos_scores, hn_scores, blocked_neg_scores = _collect_pair_tables(sorted_articles, pair_info, hn_pairs)

    if args.probe_only:
        print("\n=== 5 POSITIVE PAIRS ===")
        for r in pos_scores:
            print(f"  {r['pair'][0]} <-> {r['pair'][1]} | {r['slice']} | dt={r['delta_hours']}h | lex={r['lex_score']:.4f} | emb={r['emb_cosine']:.4f} | hyb={r['hybrid_score']:.4f}")
        print("\n=== 16 HARD NEGATIVES (sorted by emb_cosine DESC) ===")
        for r in hn_scores:
            print(f"  {r['pair'][0]} <-> {r['pair'][1]} | {r['category']} | blk={r['passed_blocking']} | dt={r['delta_hours']}h | lex={r['lex_score']:.4f} | emb={r['emb_cosine']:.4f} | hyb={r['hybrid_score']:.4f}")
        print("\n=== TOP 10 BLOCKED NEGATIVES (all pairs passing blocking, sorted by emb_cosine DESC) ===")
        for r in blocked_neg_scores[:10]:
            print(f"  {r['pair'][0]} <-> {r['pair'][1]} | dt={r['delta_hours']}h | lex={r['lex_score']:.4f} | emb={r['emb_cosine']:.4f} | hyb={r['hybrid_score']:.4f} | {r['titles'][0]} / {r['titles'][1]}")
        return 0

    runs: list[dict] = []
    # 1. Exact baseline from events.cluster_articles
    lex_clusters = events.cluster_articles(
        norm_articles,
        threshold=LEXICAL_THRESHOLD,
        typo_char_threshold=TYPO_CHAR_THRESHOLD,
        multi_ticker_threshold=MULTI_TICKER_THRESHOLD,
        ticker_window_hours=TICKER_WINDOW_HOURS,
        market_window_hours=MARKET_WINDOW_HOURS,
        duplicate_window_minutes=DUPLICATE_WINDOW_MINUTES,
        linkage="complete",
        registry=registry,
    )
    runs.append(
        evaluate_clusters_full(
            "lexical",
            LEXICAL_THRESHOLD,
            lex_clusters,
            sorted_articles,
            pair_info,
            hn_pairs,
            n_resamples=args.n_resamples,
            seed=args.seed,
        )
    )

    # 2. Embedding-only sweep
    for th in args.emb_thresholds:
        clusters = cluster_with_signals(
            sorted_articles,
            pair_info,
            score_key="emb_score",
            threshold=th,
            use_typo_shortcut=False,
            registry=registry,
        )
        runs.append(
            evaluate_clusters_full(
                "embedding_only",
                th,
                clusters,
                sorted_articles,
                pair_info,
                hn_pairs,
                n_resamples=args.n_resamples,
                seed=args.seed,
            )
        )

    # 3. Hybrid sweep
    for th in args.hybrid_thresholds:
        clusters = cluster_with_signals(
            sorted_articles,
            pair_info,
            score_key="hybrid_score",
            threshold=th,
            use_typo_shortcut=True,
            registry=registry,
        )
        runs.append(
            evaluate_clusters_full(
                "hybrid",
                th,
                clusters,
                sorted_articles,
                pair_info,
                hn_pairs,
                n_resamples=args.n_resamples,
                seed=args.seed,
            )
        )

    result = {
        "dataset_summary": eval_clustering.dataset_summary(norm_articles),
        "config": {
            "prefix": PASSAGE_PREFIX,
            "hybrid_weights": {"lexical": HYBRID_LEX_WEIGHT, "embedding": HYBRID_EMB_WEIGHT},
            "lexical_threshold": LEXICAL_THRESHOLD,
            "emb_thresholds": args.emb_thresholds,
            "hybrid_thresholds": args.hybrid_thresholds,
            "typo_char_threshold": TYPO_CHAR_THRESHOLD,
            "ticker_window_hours": TICKER_WINDOW_HOURS,
            "market_window_hours": MARKET_WINDOW_HOURS,
            "ticker_max_span_hours": TICKER_MAX_SPAN_HOURS,
            "market_max_span_hours": MARKET_MAX_SPAN_HOURS,
            "duplicate_window_minutes": DUPLICATE_WINDOW_MINUTES,
            "linkage": "complete",
            "n_resamples": args.n_resamples,
            "seed": args.seed,
        },
        "sanity_check": {
            "near_duplicate_pair": ["vn-20261222-05", "vn-20261222-06"],
            "near_duplicate_cosine": round(sim_dup, 4),
            "unrelated_pair": ["vn-20261223-07", "us-20261217-01"],
            "unrelated_cosine": round(sim_unrel, 4),
        },
        "resource_benchmark": bench,
        "runs": runs,
        "positive_pairs_scores": pos_scores,
        "hard_negative_pairs_scores": hn_scores,
        "top_blocked_negatives": blocked_neg_scores[:15],
    }

    md = format_markdown_report(result)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.md_out.write_text(md, encoding="utf-8")
    print("\n" + md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
