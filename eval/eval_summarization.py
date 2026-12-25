"""Offline extractive summarization benchmark harness (GĐ2).

Evaluates 4 methods on identical 1024-token-truncated `evidence`:
1. `lead1_raw`: `source_match(title, evidence[0], evidence)`
2. `first_valid_candidate`: `candidates[0]`
3. `title_overlap_candidate`: TF-IDF cosine + token overlap with `title` (CPU-only)
4. `bartpho_reranker`: decoder log-prob reranker via BARTpho-LoRA (or mock scorer)

Reports:
- 3 core metrics with explicit numerator / denominator and %
- 3 error buckets (`fetch_error`, `gate_reject`, `runtime_error`) per publisher
- Latency summary (mean / p50 / p95 / max / cold_start_ms)
- Reproducibility metadata and blind rubric sheet export
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import sys
from tempfile import TemporaryDirectory
import time
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import events  # noqa: E402
import summarize  # noqa: E402


BASE_MODEL = "vinai/bartpho-syllable"
BASE_REVISION = "36eee8b4d648dd99da56462edcda3c5c97f7f3de"
MAX_TOKENS = 1024
ALL_METHODS = (
    "lead1_raw",
    "first_valid_candidate",
    "title_overlap_candidate",
    "bartpho_reranker",
)
SUPPORTED_METHODS = (*ALL_METHODS, "bartpho_cached")
TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def _sha256_file(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _approx_token_count(text: str) -> int:
    return len(TOKEN_RE.findall(text)) if text else 0


def _ratio_entry(num: int, den: int) -> dict:
    return {
        "numerator": num,
        "denominator": den,
        "rate": (num / den) if den else None,
    }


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


def truncate_evidence(
    paragraphs: list[str],
    *,
    max_tokens: int = MAX_TOKENS,
    token_counter: Callable[[str], int] | None = None,
) -> list[str]:
    """Accumulate sentences from paragraphs while total token count <= max_tokens."""
    counter = token_counter if token_counter is not None else _approx_token_count
    evidence: list[str] = []
    for sent in summarize.sentences(paragraphs):
        proposed = " ".join([*evidence, sent])
        if counter(proposed) > max_tokens:
            break
        evidence.append(sent)
    return evidence


def extract_candidates(
    title: str,
    evidence: list[str],
    *,
    max_candidates: int = summarize.MAX_SENTENCE_CANDIDATES,
) -> list[str]:
    """Extract deduplicated source_match-approved candidate sentences."""
    return list(
        dict.fromkeys(
            sent for sent in evidence if summarize.source_match(title, sent, evidence)
        )
    )[:max_candidates]


def _content_tokens(text: str) -> list[str]:
    norm = events.normalize_text(text)
    return [tok for tok in norm.split() if tok and tok not in events.STOPWORDS]


def _tfidf_cosine(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    dot = sum(w * vec_b.get(tok, 0.0) for tok, w in vec_a.items())
    if dot == 0.0:
        return 0.0
    na = math.sqrt(sum(w * w for w in vec_a.values()))
    nb = math.sqrt(sum(w * w for w in vec_b.values()))
    return dot / (na * nb) if (na and nb) else 0.0


def run_lead1_raw(title: str, evidence: list[str]) -> str | None:
    if not evidence:
        return None
    return summarize.source_match(title, evidence[0], evidence)


def run_first_valid_candidate(
    title: str,
    evidence: list[str],
    candidates: list[str] | None = None,
) -> str | None:
    cands = candidates if candidates is not None else extract_candidates(title, evidence)
    return cands[0] if cands else None


def run_title_overlap_candidate(
    title: str,
    evidence: list[str],
    candidates: list[str] | None = None,
) -> str | None:
    cands = candidates if candidates is not None else extract_candidates(title, evidence)
    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]

    docs = [_content_tokens(title), *(_content_tokens(c) for c in cands)]
    n_docs = len(docs)
    df: Counter[str] = Counter()
    for tokens in docs:
        for tok in set(tokens):
            df[tok] += 1
    idf = {tok: math.log((n_docs + 1.0) / (count + 1.0)) + 1.0 for tok, count in df.items()}

    def _vec(tokens: list[str]) -> dict[str, float]:
        tf = Counter(tokens)
        return {tok: count * idf[tok] for tok, count in tf.items()}

    title_tokens = docs[0]
    title_set = set(title_tokens)
    title_vec = _vec(title_tokens)

    best_idx = 0
    best_key = (-1.0, -1.0, 0)
    for idx, cand_tokens in enumerate(docs[1:]):
        cand_set = set(cand_tokens)
        union = len(title_set | cand_set)
        jaccard = (len(title_set & cand_set) / union) if union else 0.0
        cos = _tfidf_cosine(title_vec, _vec(cand_tokens))
        key = (round(cos, 12), round(jaccard, 12), -idx)
        if key > best_key:
            best_key = key
            best_idx = idx
    return cands[best_idx]


def run_bartpho_reranker(
    title: str,
    evidence: list[str],
    candidates: list[str],
    *,
    scorer: Callable[[list[str], list[str]], list[float]] | None = None,
) -> str | None:
    """Select best candidate using BARTpho scorer (returns scores aligned to candidates)."""
    if not candidates:
        return None
    if scorer is None:
        raise RuntimeError("BARTpho scorer unavailable")
    scores = scorer(evidence, candidates)
    if len(scores) != len(candidates):
        raise ValueError(f"Scorer returned {len(scores)} scores for {len(candidates)} candidates")
    best_idx = None
    best_score = float("-inf")
    for idx, score in enumerate(scores):
        if not math.isfinite(score):
            continue
        if score > best_score:
            best_score = score
            best_idx = idx
    return candidates[best_idx] if best_idx is not None else None


def load_summary_cache(path: Path) -> dict[str, dict]:
    """Load summary-cache.json mapping article URL to cached record dict."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in summary cache: {path}")
    return data


def run_bartpho_cached(
    url: str,
    summary_cache: dict[str, dict] | None,
) -> tuple[str | None, str | None, dict | None]:
    """Read cached BARTpho summary (or summary_to_recheck fallback) from summary-cache.json."""
    if summary_cache is None:
        raise RuntimeError("Summary cache unavailable")
    rec = summary_cache.get(url)
    if not isinstance(rec, dict):
        return None, None, None
    summary = rec.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary.strip(), "summary", rec
    recheck = rec.get("summary_to_recheck")
    if isinstance(recheck, str) and recheck.strip():
        return recheck.strip(), "summary_to_recheck", rec
    return None, None, rec


def _make_bartpho_scorer(torch, tokenizer, model) -> Callable[[list[str], list[str]], list[float]]:
    from transformers.modeling_outputs import BaseModelOutput

    def _score(evidence: list[str], candidates: list[str]) -> list[float]:
        inputs = tokenizer(" ".join(evidence), return_tensors="pt", return_token_type_ids=False)
        targets = tokenizer(text_target=candidates, padding=True, return_tensors="pt", return_token_type_ids=False)
        labels = targets["input_ids"].masked_fill(targets["attention_mask"] == 0, -100)
        batch_size = len(candidates)
        with torch.inference_mode():
            encoded = model.get_encoder()(**inputs, return_dict=True)
            encoder_outputs = BaseModelOutput(
                last_hidden_state=encoded.last_hidden_state.expand(batch_size, -1, -1)
            )
            logits = model(
                encoder_outputs=encoder_outputs,
                attention_mask=inputs["attention_mask"].expand(batch_size, -1),
                labels=labels,
                use_cache=False,
            ).logits
            log_probs = logits.log_softmax(dim=-1).gather(-1, targets["input_ids"].unsqueeze(-1)).squeeze(-1)
            mask = targets["attention_mask"].bool()
            scores = log_probs.masked_fill(~mask, 0).sum(dim=-1) / mask.sum(dim=-1)
            return [float(s) for s in scores.tolist()]

    return _score


def is_rubric_pass(entry: dict) -> bool:
    """Pass iff all 3 binary rubric criteria are True."""
    return bool(entry.get("main_idea_ok")) and bool(entry.get("subject_ok")) and bool(entry.get("numbers_ok"))


def latency_summary(latencies_ms: list[float], *, cold_start_ms: float | None = None) -> dict:
    if not latencies_ms:
        return {
            "count": 0,
            "mean_ms": 0.0,
            "p50_ms": 0.0,
            "p95_ms": 0.0,
            "max_ms": 0.0,
            "total_ms": 0.0,
            "cold_start_ms": cold_start_ms,
        }
    ordered = sorted(latencies_ms)
    total = sum(ordered)
    return {
        "count": len(ordered),
        "mean_ms": round(total / len(ordered), 4),
        "p50_ms": round(_percentile(ordered, 0.50), 4),
        "p95_ms": round(_percentile(ordered, 0.95), 4),
        "max_ms": round(ordered[-1], 4),
        "total_ms": round(total, 4),
        "cold_start_ms": round(cold_start_ms, 4) if cold_start_ms is not None else None,
    }


def _build_metadata(
    *,
    dataset_version: str,
    tokenizer_mode: str,
    max_tokens: int,
    max_candidates: int,
    summary_cache_sha256: str | None = None,
) -> dict:
    return {
        "dataset_version": dataset_version,
        "splitter_and_gate_sha256": _sha256_file(REPO_ROOT / "summarize.py"),
        "base_model": BASE_MODEL,
        "base_revision": BASE_REVISION,
        "adapter_sha256": _sha256_file(summarize.ADAPTER_BUNDLE),
        "summary_revision": summarize.SUMMARY_REVISION,
        "summary_cache_sha256": summary_cache_sha256,
        "tokenizer_mode": tokenizer_mode,
        "config": {
            "MAX_EXCERPT_WORDS": summarize.MAX_EXCERPT_WORDS,
            "MAX_SENTENCE_CANDIDATES": max_candidates,
            "max_tokens": max_tokens,
        },
    }


def evaluate_summarization(
    items: list[dict],
    paragraphs_by_url: dict[str, list[str]],
    *,
    methods: tuple[str, ...] = ALL_METHODS,
    dataset_version: str = "unspecified",
    max_tokens: int = MAX_TOKENS,
    max_candidates: int = summarize.MAX_SENTENCE_CANDIDATES,
    token_counter: Callable[[str], int] | None = None,
    tokenizer_mode: str = "regex_approx",
    bartpho_scorer: Callable[[list[str], list[str]], list[float]] | None = None,
    bartpho_error: str | None = None,
    cold_start_ms: float | None = None,
    summary_cache: dict[str, dict] | None = None,
    summary_cache_sha256: str | None = None,
    rubric_by_key: dict[tuple[str, str], dict] | None = None,
) -> dict:
    """Evaluate selected summarization methods on identical 1024-token evidence."""
    for m in methods:
        if m not in SUPPORTED_METHODS:
            raise ValueError(f"Unknown summarization method: {m}")

    per_method_records: dict[str, list[dict]] = {m: [] for m in methods}
    latencies: dict[str, list[float]] = {m: [] for m in methods}

    for item in items:
        url = item["url"]
        title = item["title"]
        publisher = item.get("publisher") or "unknown"
        fetch_status = item.get("fetch_status", "ok")
        paragraphs = paragraphs_by_url.get(url)

        usable = fetch_status == "ok" and isinstance(paragraphs, list) and len(paragraphs) > 0
        evidence: list[str] = []
        candidates: list[str] = []
        if usable:
            evidence = truncate_evidence(paragraphs, max_tokens=max_tokens, token_counter=token_counter)
            candidates = extract_candidates(title, evidence, max_candidates=max_candidates)

        for method in methods:
            t0 = time.perf_counter()
            summary: str | None = None
            status = "ok"
            error_detail: str | None = None
            verbatim_ok: bool | None = None
            cached_source: str | None = None

            if method == "bartpho_cached":
                try:
                    summary, cached_source, rec = run_bartpho_cached(url, summary_cache)
                    if summary is not None:
                        status = "ok"
                        verbatim_ok = (
                            (summarize.source_match(title, summary, evidence) == summary)
                            if usable
                            else None
                        )
                    elif not usable or (isinstance(rec, dict) and rec.get("summary_retry_at")):
                        status = "fetch_error"
                        error_detail = (
                            (item.get("error_type") or "missing_paragraphs")
                            if not usable
                            else "cached_fetch_retry"
                        )
                    else:
                        status = "gate_reject"
                        error_detail = "cached_null" if isinstance(rec, dict) else "not_in_cache"
                except (RuntimeError, ValueError, ImportError, OSError) as err:
                    summary = None
                    status = "runtime_error"
                    error_detail = f"{type(err).__name__}: {err}"
            elif not usable:
                status = "fetch_error"
                error_detail = item.get("error_type") or "missing_paragraphs"
            else:
                try:
                    if method == "lead1_raw":
                        summary = run_lead1_raw(title, evidence)
                    elif method == "first_valid_candidate":
                        summary = run_first_valid_candidate(title, evidence, candidates)
                    elif method == "title_overlap_candidate":
                        summary = run_title_overlap_candidate(title, evidence, candidates)
                    elif method == "bartpho_reranker":
                        if bartpho_error is not None or bartpho_scorer is None:
                            raise RuntimeError(bartpho_error or "BARTpho scorer unavailable")
                        summary = run_bartpho_reranker(
                            title, evidence, candidates, scorer=bartpho_scorer
                        )
                    if summary is None:
                        status = "gate_reject"
                    else:
                        verbatim_ok = summarize.source_match(title, summary, evidence) == summary
                except (RuntimeError, ValueError, ImportError, OSError) as err:
                    summary = None
                    status = "runtime_error"
                    error_detail = f"{type(err).__name__}: {err}"

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies[method].append(elapsed_ms)

            rubric_entry = rubric_by_key.get((url, method)) if rubric_by_key else None
            rubric_pass = is_rubric_pass(rubric_entry) if rubric_entry is not None else None

            pred_record = {
                "article_id": item.get("article_id"),
                "url": url,
                "title": title,
                "publisher": publisher,
                "market": item.get("market"),
                "status": status,
                "summary": summary,
                "verbatim_ok": verbatim_ok,
                "error_detail": error_detail,
                "latency_ms": round(elapsed_ms, 4),
                "rubric_pass": rubric_pass,
            }
            if method == "bartpho_cached":
                pred_record["cached_source"] = cached_source
            per_method_records[method].append(pred_record)

    methods_summary: dict[str, dict] = {}
    for method in methods:
        recs = per_method_records[method]
        total = len(recs)
        summarized = sum(1 for r in recs if r["status"] == "ok")
        fallback_count = total - summarized

        bucket_counts = Counter(r["status"] for r in recs)
        by_pub: dict[str, dict] = {}
        publishers = sorted({r["publisher"] for r in recs})
        for pub in publishers:
            pub_recs = [r for r in recs if r["publisher"] == pub]
            pub_total = len(pub_recs)
            pub_counts = Counter(r["status"] for r in pub_recs)
            by_pub[pub] = {
                "total": pub_total,
                "ok": _ratio_entry(pub_counts.get("ok", 0), pub_total),
                "fetch_error": _ratio_entry(pub_counts.get("fetch_error", 0), pub_total),
                "gate_reject": _ratio_entry(pub_counts.get("gate_reject", 0), pub_total),
                "runtime_error": _ratio_entry(pub_counts.get("runtime_error", 0), pub_total),
            }

        has_rubric = rubric_by_key is not None
        rubric_pass_count = sum(1 for r in recs if r["status"] == "ok" and r["rubric_pass"] is True)
        rubric_annotated_ok = sum(1 for r in recs if r["status"] == "ok" and r["rubric_pass"] is not None)

        if has_rubric and rubric_annotated_ok > 0:
            pass_given_sum = _ratio_entry(rubric_pass_count, rubric_annotated_ok)
            end_to_end = _ratio_entry(rubric_pass_count, total)
        else:
            pass_given_sum = {"numerator": 0 if has_rubric else None, "denominator": summarized, "rate": None}
            end_to_end = {"numerator": 0 if has_rubric else None, "denominator": total, "rate": None}

        methods_summary[method] = {
            "metrics": {
                "fallback_rate": _ratio_entry(fallback_count, total),
                "rubric_pass_given_summarized": pass_given_sum,
                "end_to_end_usable_rate": end_to_end,
            },
            "error_buckets": {
                "overall": {
                    "ok": _ratio_entry(bucket_counts.get("ok", 0), total),
                    "fetch_error": _ratio_entry(bucket_counts.get("fetch_error", 0), total),
                    "gate_reject": _ratio_entry(bucket_counts.get("gate_reject", 0), total),
                    "runtime_error": _ratio_entry(bucket_counts.get("runtime_error", 0), total),
                },
                "by_publisher": by_pub,
            },
            "latency": latency_summary(
                latencies[method],
                cold_start_ms=cold_start_ms if method == "bartpho_reranker" else None,
            ),
            "predictions": recs,
        }

    return {
        "metadata": _build_metadata(
            dataset_version=dataset_version,
            tokenizer_mode=tokenizer_mode,
            max_tokens=max_tokens,
            max_candidates=max_candidates,
            summary_cache_sha256=summary_cache_sha256,
        ),
        "total_articles": len(items),
        "methods": methods_summary,
    }


def export_blind_sheet(
    report: dict,
    sheet_out: Path,
    key_out: Path,
    *,
    seed: int = 42,
) -> tuple[list[dict], dict[str, dict]]:
    """Export shuffled method-blind rubric sheet JSONL and a separate mapping key JSON."""
    entries: list[tuple[str, str, dict]] = []
    for method, mdata in report.get("methods", {}).items():
        for pred in mdata.get("predictions", []):
            if pred["status"] == "ok" and pred.get("summary"):
                entries.append((pred["url"], method, pred))

    rng = random.Random(seed)
    rng.shuffle(entries)

    sheet_rows: list[dict] = []
    mapping: dict[str, dict] = {}
    for idx, (url, method, pred) in enumerate(entries, start=1):
        blind_id = f"blind-{idx:04d}"
        sheet_rows.append(
            {
                "blind_id": blind_id,
                "url": url,
                "title": pred.get("title", ""),
                "publisher": pred.get("publisher"),
                "summary": pred["summary"],
                "main_idea_ok": None,
                "subject_ok": None,
                "numbers_ok": None,
                "note": "",
            }
        )
        mapping[blind_id] = {"url": url, "method": method}

    sheet_out = Path(sheet_out)
    key_out = Path(key_out)
    sheet_out.parent.mkdir(parents=True, exist_ok=True)
    key_out.parent.mkdir(parents=True, exist_ok=True)
    sheet_out.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sheet_rows),
        encoding="utf-8",
    )
    key_out.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return sheet_rows, mapping


def load_paragraphs_jsonl(path: Path) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    if not path.exists():
        return result
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if isinstance(row.get("url"), str) and isinstance(row.get("paragraphs"), list):
            result[row["url"]] = row["paragraphs"]
    return result


def load_rubric_jsonl(
    path: Path,
    blind_key_path: Path | None = None,
) -> dict[tuple[str, str], dict]:
    """Load rubric annotations keyed by (url, method), decoding blind_id rows via blind_key_path."""
    key_map: dict[str, dict] | None = None
    if blind_key_path is not None:
        key_map = json.loads(Path(blind_key_path).read_text(encoding="utf-8"))

    rubric: dict[tuple[str, str], dict] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if any(row.get(flag) is None for flag in ("main_idea_ok", "subject_ok", "numbers_ok")):
            continue
        if row.get("url") and row.get("method"):
            rubric[(row["url"], row["method"])] = row
        elif row.get("blind_id"):
            if key_map is None:
                raise ValueError("Rubric contains blind_id rows; pass --blind-key to decode them")
            blind_id = row["blind_id"]
            entry = key_map.get(blind_id)
            if entry is None:
                raise ValueError(f"Unknown blind_id: {blind_id}")
            if row.get("url") and row["url"] != entry["url"]:
                raise ValueError(f"URL mismatch for {blind_id}")
            rubric[(entry["url"], entry["method"])] = row
    return rubric


_load_rubric_jsonl = load_rubric_jsonl


def _fmt_ratio(entry: dict) -> str:
    num, den, rate = entry["numerator"], entry["denominator"], entry["rate"]
    if num is None or rate is None:
        return f"n/a ({den})"
    return f"{num}/{den} ({rate:.1%})"


def format_markdown_report(report: dict) -> str:
    meta = report["metadata"]
    lines = [
        "# Summarization Evaluation",
        "",
        f"- Dataset: `{meta['dataset_version']}` (`{report['total_articles']}` articles)",
        f"- Base model: `{meta['base_model']}@{meta['base_revision']}`",
        f"- Adapter SHA-256: `{meta['adapter_sha256']}`",
        f"- Splitter/gate SHA-256: `{meta['splitter_and_gate_sha256']}`",
        f"- Tokenizer mode: `{meta['tokenizer_mode']}`, config: `{meta['config']}`",
        "",
        "| Method | Fallback Rate | Rubric Pass \\| Summarized | E2E Usable Rate | fetch_err | gate_rej | runtime_err | Mean ms | p95 ms | Cold-start ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for method, mdata in report["methods"].items():
        mt = mdata["metrics"]
        eb = mdata["error_buckets"]["overall"]
        lt = mdata["latency"]
        cs = f"{lt['cold_start_ms']:.1f}" if lt["cold_start_ms"] is not None else "n/a"
        lines.append(
            f"| `{method}` | {_fmt_ratio(mt['fallback_rate'])} | "
            f"{_fmt_ratio(mt['rubric_pass_given_summarized'])} | {_fmt_ratio(mt['end_to_end_usable_rate'])} | "
            f"{_fmt_ratio(eb['fetch_error'])} | {_fmt_ratio(eb['gate_reject'])} | {_fmt_ratio(eb['runtime_error'])} | "
            f"{lt['mean_ms']:.2f} | {lt['p95_ms']:.2f} | {cs} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate extractive summarization methods on a frozen snapshot.")
    parser.add_argument("--manifest", required=True, type=Path, help="Metadata manifest JSON from collect_snapshot.py.")
    parser.add_argument("--local-paragraphs", type=Path, default=None, help="Override path to local paragraphs.jsonl.")
    parser.add_argument("--methods", nargs="+", default=list(ALL_METHODS), choices=SUPPORTED_METHODS)
    parser.add_argument("--summary-cache", type=Path, default=None, help="Path to summary-cache.json for bartpho_cached.")
    parser.add_argument("--rubric", type=Path, default=None, help="Optional rubric JSONL with (url, method) or blind_id rows and 3 binary flags.")
    parser.add_argument("--blind-key", type=Path, default=None, help="Mapping key JSON from --export-blind-sheet to decode blind_id rows in --rubric.")
    parser.add_argument("--export-blind-sheet", type=Path, default=None, help="Write blind rubric sheet JSONL.")
    parser.add_argument("--blind-key-out", type=Path, default=None, help="Write blind sheet mapping key JSON.")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if args.local_paragraphs is not None:
        local_path = args.local_paragraphs
    else:
        rel = manifest.get("local_fulltext_relpath", "")
        cand = Path(rel)
        local_path = cand if cand.is_absolute() else (REPO_ROOT / cand)
    paragraphs_by_url = load_paragraphs_jsonl(local_path)
    rubric_by_key = (
        load_rubric_jsonl(args.rubric, blind_key_path=args.blind_key)
        if args.rubric
        else None
    )

    bartpho_scorer = None
    bartpho_error = None
    cold_start_ms = None
    token_counter = None
    tokenizer_mode = "regex_approx"

    if "bartpho_reranker" in args.methods:
        token, key = os.environ.get("HF_TOKEN"), os.environ.get("BARTPHO_BUNDLE_KEY")
        if not token or not key:
            bartpho_error = "Missing HF_TOKEN or BARTPHO_BUNDLE_KEY"
        else:
            t_start = time.perf_counter()
            try:
                with TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    summarize.unpack_adapter(root, key)
                    torch, tokenizer, model = summarize.load_model(root, token)
                    cold_start_ms = (time.perf_counter() - t_start) * 1000.0
                    token_counter = lambda s: len(tokenizer.encode(s, verbose=False))
                    tokenizer_mode = "bartpho_exact"
                    bartpho_scorer = _make_bartpho_scorer(torch, tokenizer, model)
            except Exception as err:
                bartpho_error = f"{type(err).__name__}: {err}"

    summary_cache = None
    summary_cache_sha256 = None
    if "bartpho_cached" in args.methods:
        cache_path = args.summary_cache if args.summary_cache is not None else (REPO_ROOT / "summary-cache.json")
        if cache_path.exists():
            summary_cache = load_summary_cache(cache_path)
            summary_cache_sha256 = _sha256_file(cache_path)

    report = evaluate_summarization(
        manifest.get("items", []),
        paragraphs_by_url,
        methods=tuple(args.methods),
        dataset_version=manifest.get("dataset_version", "unspecified"),
        token_counter=token_counter,
        tokenizer_mode=tokenizer_mode,
        bartpho_scorer=bartpho_scorer,
        bartpho_error=bartpho_error,
        cold_start_ms=cold_start_ms,
        summary_cache=summary_cache,
        summary_cache_sha256=summary_cache_sha256,
        rubric_by_key=rubric_by_key,
    )

    md = format_markdown_report(report)
    print(md)

    if args.export_blind_sheet:
        key_out = args.blind_key_out or args.export_blind_sheet.with_suffix(".key.json")
        export_blind_sheet(report, args.export_blind_sheet, key_out)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
