"""Zero-cost operational telemetry and anti-survivorship-bias reporting for Market Brief."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen


HEALTH_SCHEMA_VERSION = 1
HEALTH_WINDOW_DAYS = 14
HEALTH_MAX_RECORDS = 336
SURVIVORSHIP_BIAS_NOTE = (
    "IMPORTANT: site/health.json only records published builds that passed the validation gate. "
    "It MUST NOT be used to compute Update Success Rate (survivorship bias). "
    "Compute real Update Success Rate and Build Duration (including failed/cancelled runs) "
    "from the GitHub Actions Workflow Runs API via `python ops.py`."
)


def _parse_iso(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _round_rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 4)


def _iter_articles(articles_by_market: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for market in ("vn", "us"):
        group = articles_by_market.get(market, [])
        if isinstance(group, list):
            items.extend(item for item in group if isinstance(item, dict))
    for market, group in articles_by_market.items():
        if market in ("vn", "us") or not isinstance(group, list):
            continue
        items.extend(item for item in group if isinstance(item, dict))
    return items


def classify_article_fallback_buckets(
    articles_by_market: dict[str, list[dict[str, Any]]],
    summarize_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Partition non-summarized articles into fetch_error, gate_reject, and runtime_error."""
    stats = summarize_stats or {}
    runtime_urls = set(stats.get("runtime_failed_urls") or ())
    fetch_urls = set(stats.get("fetch_failed_urls") or ())
    reader_unavailable = bool(stats.get("reader_unavailable"))
    credentials_unavailable = bool(stats.get("credentials_unavailable"))
    inference_error = bool(stats.get("inference_error"))

    buckets = {"fetch_error": 0, "gate_reject": 0, "runtime_error": 0}
    total_articles = 0
    summarized_count = 0

    for article in _iter_articles(articles_by_market):
        total_articles += 1
        summary = article.get("summary")
        if isinstance(summary, str) and summary.strip():
            summarized_count += 1
            continue

        url = article.get("url", "")
        has_revision = bool(article.get("summary_revision"))
        has_retry = bool(article.get("summary_retry_at"))
        has_recheck = bool(article.get("summary_to_recheck"))

        if url in runtime_urls or (
            (credentials_unavailable or inference_error)
            and not has_revision
            and not has_retry
            and not has_recheck
        ):
            buckets["runtime_error"] += 1
        elif (
            url in fetch_urls
            or has_retry
            or has_recheck
            or (reader_unavailable and not has_revision)
        ):
            buckets["fetch_error"] += 1
        elif has_revision:
            buckets["gate_reject"] += 1
        elif inference_error or credentials_unavailable:
            buckets["runtime_error"] += 1
        else:
            buckets["fetch_error"] += 1

    fallback_total = total_articles - summarized_count
    return {
        "total": fallback_total,
        "rate": _round_rate(fallback_total, total_articles),
        "buckets": buckets,
    }


def compute_ticker_coverage(articles_by_market: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Compute share of published articles tagged with at least one ticker."""
    total = 0
    tagged = 0
    by_market: dict[str, dict[str, Any]] = {}

    for market in ("vn", "us"):
        group = articles_by_market.get(market, [])
        if not isinstance(group, list):
            group = []
        market_total = 0
        market_tagged = 0
        for article in group:
            if not isinstance(article, dict):
                continue
            market_total += 1
            tickers = article.get("tickers")
            if isinstance(tickers, list) and any(isinstance(t, str) and t for t in tickers):
                market_tagged += 1
        total += market_total
        tagged += market_tagged
        by_market[market] = {
            "tagged": market_tagged,
            "total": market_total,
            "rate": _round_rate(market_tagged, market_total),
        }

    return {
        "tagged_articles": tagged,
        "total_articles": total,
        "rate": _round_rate(tagged, total),
        "by_market": by_market,
    }


def compute_freshness(
    articles_by_market: dict[str, list[dict[str, Any]]],
    now: datetime,
) -> dict[str, Any]:
    """Compute newest article timestamp and age in seconds overall and per market."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    overall_newest: datetime | None = None
    by_market: dict[str, dict[str, Any]] = {}

    for market in ("vn", "us"):
        group = articles_by_market.get(market, [])
        if not isinstance(group, list):
            group = []
        newest: datetime | None = None
        count = 0
        for article in group:
            if not isinstance(article, dict):
                continue
            count += 1
            published = _parse_iso(article.get("published_at"))
            if published is not None and (newest is None or published > newest):
                newest = published
        if newest is not None and (overall_newest is None or newest > overall_newest):
            overall_newest = newest
        age_sec = round((now - newest).total_seconds(), 1) if newest is not None else None
        by_market[market] = {
            "count": count,
            "newest_article_at": newest.isoformat() if newest is not None else None,
            "newest_article_age_sec": age_sec,
        }

    overall_age = round((now - overall_newest).total_seconds(), 1) if overall_newest is not None else None
    return {
        "updated_at": now.isoformat(),
        "newest_article_at": overall_newest.isoformat() if overall_newest is not None else None,
        "newest_article_age_sec": overall_age,
        "by_market": by_market,
    }


def evaluate_run_status(
    feed_results: list[dict[str, Any]],
    prior_summarized_count: int,
    current_summarized_count: int,
    summarize_stats: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    """Classify a publishable build as healthy or degraded (soft-warnings only)."""
    stats = summarize_stats or {}
    reasons: list[str] = []

    total_feeds = len(feed_results)
    unavailable_count = sum(1 for item in feed_results if not item.get("ok"))
    if 0 < unavailable_count < total_feeds:
        reasons.append(f"rss_feeds_unavailable:{unavailable_count}/{total_feeds}")

    if prior_summarized_count > 0 and (
        current_summarized_count == 0
        or (prior_summarized_count - current_summarized_count) >= 2
        or current_summarized_count < (prior_summarized_count * 0.8)
    ):
        reasons.append(f"verified_summaries_dropped:{prior_summarized_count}->{current_summarized_count}")

    if stats.get("reader_unavailable"):
        reasons.append("reader_unavailable")

    if stats.get("credentials_unavailable"):
        reasons.append("credentials_unavailable")

    if stats.get("inference_error") or int(stats.get("pending_runtime_failed") or 0) > 0:
        reasons.append("inference_runtime_error")

    status = "degraded" if reasons else "healthy"
    return status, reasons


def build_health_record(
    started_at: datetime,
    finished_at: datetime,
    durations: dict[str, float],
    feed_results: list[dict[str, Any]],
    articles_by_market: dict[str, list[dict[str, Any]]],
    raw_selected_by_market: dict[str, list[dict[str, Any]]],
    prior_summarized_count: int,
    summarize_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one compact health record for site/health.json and step summary output."""
    stats = summarize_stats or {}
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=timezone.utc)

    fallback = classify_article_fallback_buckets(raw_selected_by_market, stats)
    ticker_coverage = compute_ticker_coverage(articles_by_market)
    total_articles = ticker_coverage["total_articles"]
    summarized_count = total_articles - fallback["total"]

    status, degraded_reasons = evaluate_run_status(
        feed_results=feed_results,
        prior_summarized_count=prior_summarized_count,
        current_summarized_count=summarized_count,
        summarize_stats=stats,
    )

    rss_feeds = [
        {
            "publisher": item.get("publisher"),
            "url": item.get("url"),
            "section": item.get("section"),
            "ok": bool(item.get("ok")),
            "article_count": int(item.get("article_count") or 0),
            "error": item.get("error"),
        }
        for item in feed_results
    ]
    unavailable_feeds = [item["url"] for item in rss_feeds if not item["ok"] and item.get("url")]

    fetch_errors = list(stats.get("fetch_errors") or [])
    by_publisher = stats.get("publisher_fetch_errors") or {}
    duration_rss = round(float(durations.get("rss", 0.0)), 3)
    duration_summarize = round(float(durations.get("summarize", 0.0)), 3)
    duration_render = round(float(durations.get("render", 0.0)), 3)
    duration_total = round(
        float(durations.get("total", duration_rss + duration_summarize + duration_render)),
        3,
    )

    return {
        "started_at": started_at.astimezone(timezone.utc).isoformat(),
        "finished_at": finished_at.astimezone(timezone.utc).isoformat(),
        "status": status,
        "degraded_reasons": degraded_reasons,
        "duration_sec": {
            "rss": duration_rss,
            "summarize": duration_summarize,
            "render": duration_render,
            "total": duration_total,
        },
        "freshness": compute_freshness(articles_by_market, finished_at),
        "rss_feeds": rss_feeds,
        "unavailable_feeds": unavailable_feeds,
        "html_fetch_errors": {
            "total": len(fetch_errors),
            "by_publisher": by_publisher,
            "samples": fetch_errors[:25],
        },
        "nlp": {
            "total_articles": total_articles,
            "summarized_count": summarized_count,
            "prior_summarized_count": prior_summarized_count,
            "reader_unavailable": bool(stats.get("reader_unavailable")),
            "credentials_unavailable": bool(stats.get("credentials_unavailable")),
            "inference_error": stats.get("inference_error"),
            "fallback": fallback,
            "ticker_coverage": ticker_coverage,
        },
    }


def load_health_document(path: Path | str) -> dict[str, Any] | None:
    """Load an existing site/health.json file, returning None if missing or corrupt."""
    target = Path(path)
    if not target.exists():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def update_health_document(
    prior_doc: dict[str, Any] | None,
    run_record: dict[str, Any],
    max_days: int = HEALTH_WINDOW_DAYS,
    max_records: int = HEALTH_MAX_RECORDS,
) -> dict[str, Any]:
    """Append run_record and prune to the rolling window (max_days, max_records)."""
    existing_runs: list[dict[str, Any]] = []
    if isinstance(prior_doc, dict) and isinstance(prior_doc.get("runs"), list):
        existing_runs = [item for item in prior_doc["runs"] if isinstance(item, dict)]

    combined = [*existing_runs, run_record]
    anchor = _parse_iso(run_record.get("finished_at")) or datetime.now(timezone.utc)
    cutoff = anchor - timedelta(days=max_days)

    kept: list[tuple[datetime, dict[str, Any]]] = []
    for item in combined:
        stamp = _parse_iso(item.get("finished_at"))
        if stamp is None or stamp < cutoff:
            continue
        kept.append((stamp, item))

    kept.sort(key=lambda pair: pair[0])
    pruned = [item for _, item in kept[-max_records:]]

    return {
        "schema_version": HEALTH_SCHEMA_VERSION,
        "note": SURVIVORSHIP_BIAS_NOTE,
        "survivorship_bias_warning": True,
        "retention": {
            "max_days": max_days,
            "max_records": max_records,
        },
        "latest": run_record,
        "runs": pruned,
    }


def format_step_summary(run_record: dict[str, Any]) -> str:
    """Format a concise Markdown summary suitable for $GITHUB_STEP_SUMMARY."""
    dur = run_record.get("duration_sec", {})
    fresh = run_record.get("freshness", {})
    nlp = run_record.get("nlp", {})
    fallback = nlp.get("fallback", {})
    buckets = fallback.get("buckets", {})
    coverage = nlp.get("ticker_coverage", {})
    html_errs = run_record.get("html_fetch_errors", {})
    reasons = run_record.get("degraded_reasons") or []
    unavailable = run_record.get("unavailable_feeds") or []

    lines = [
        "### Market Brief Build Health",
        "",
        f"- **Status:** `{run_record.get('status', 'unknown')}`"
        + (f" ({', '.join(f'`{r}`' for r in reasons)})" if reasons else ""),
        f"- **Window:** `{run_record.get('started_at')}` → `{run_record.get('finished_at')}`",
        (
            f"- **Durations (sec):** total `{dur.get('total', 0)}` | "
            f"rss `{dur.get('rss', 0)}` | summarize `{dur.get('summarize', 0)}` | render `{dur.get('render', 0)}`"
        ),
        (
            f"- **Freshness:** newest `{fresh.get('newest_article_at') or 'n/a'}` "
            f"(age `{fresh.get('newest_article_age_sec')}`s)"
        ),
        (
            f"- **RSS feeds unavailable:** `{len(unavailable)}`"
            + (f" ({', '.join(f'`{u}`' for u in unavailable)})" if unavailable else "")
        ),
        (
            f"- **HTML fetch errors:** `{html_errs.get('total', 0)}` "
            f"(by publisher: `{json.dumps(html_errs.get('by_publisher', {}), ensure_ascii=False)}`)"
        ),
        (
            f"- **NLP summaries:** `{nlp.get('summarized_count', 0)}/{nlp.get('total_articles', 0)}` "
            f"(prior `{nlp.get('prior_summarized_count', 0)}`)"
        ),
        (
            f"- **Fallback buckets:** total `{fallback.get('total', 0)}` "
            f"| `fetch_error={buckets.get('fetch_error', 0)}` "
            f"| `gate_reject={buckets.get('gate_reject', 0)}` "
            f"| `runtime_error={buckets.get('runtime_error', 0)}`"
        ),
        (
            f"- **Ticker coverage:** `{coverage.get('tagged_articles', 0)}/{coverage.get('total_articles', 0)}` "
            f"(`{round(coverage.get('rate', 0.0) * 100, 1)}%`)"
        ),
        "",
        f"> {SURVIVORSHIP_BIAS_NOTE}",
        "",
    ]
    return "\n".join(lines)


def write_github_step_summary(run_record: dict[str, Any], summary_path: Path | str | None = None) -> bool:
    """Append concise health summary to $GITHUB_STEP_SUMMARY when configured."""
    target_raw = summary_path if summary_path is not None else os.environ.get("GITHUB_STEP_SUMMARY")
    if not target_raw:
        return False
    target = Path(target_raw)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(format_step_summary(run_record))
    return True


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(sorted_values[0], 2)
    rank = (len(sorted_values) - 1) * pct
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return round(sorted_values[low], 2)
    weight = rank - low
    return round(sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight, 2)


def _summarize_durations(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "min": None, "mean": None, "median": None, "p95": None, "max": None}
    ordered = sorted(values)
    mean_val = sum(ordered) / len(ordered)
    return {
        "count": len(ordered),
        "min": round(ordered[0], 2),
        "mean": round(mean_val, 2),
        "median": _percentile(ordered, 0.5),
        "p95": _percentile(ordered, 0.95),
        "max": round(ordered[-1], 2),
    }


def load_actions_runs_json(path: Path | str) -> list[dict[str, Any]]:
    """Load workflow runs from a saved GitHub Actions API response JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("workflow_runs"), list):
        return [item for item in data["workflow_runs"] if isinstance(item, dict)]
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    raise ValueError("Expected JSON list or object containing 'workflow_runs' list.")


def fetch_actions_workflow_runs(
    repo: str,
    workflow: str = "publish.yml",
    days: int = HEALTH_WINDOW_DAYS,
    token: str | None = None,
    per_page: int = 100,
    max_pages: int = 10,
) -> list[dict[str, Any]]:
    """Fetch workflow runs (including failures/cancellations) from GitHub Actions REST API."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "market-brief-ops/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    collected: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        query = urlencode({"per_page": per_page, "page": page, "created": f">={since}"})
        url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?{query}"
        request = Request(url, headers=headers)
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        batch = payload.get("workflow_runs", []) if isinstance(payload, dict) else []
        if not batch:
            break
        collected.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < per_page:
            break
    return collected


def analyze_actions_runs(
    runs: list[dict[str, Any]],
    window_days: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute true Update Success Rate and Build Duration including failed/cancelled runs."""
    anchor = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = anchor - timedelta(days=window_days) if window_days is not None else None

    filtered: list[dict[str, Any]] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        created = _parse_iso(run.get("created_at"))
        if cutoff is not None and created is not None and created < cutoff:
            continue
        filtered.append(run)

    by_conclusion: Counter[str] = Counter()
    by_event: Counter[str] = Counter()
    completed_runs = 0
    in_progress_runs = 0
    all_durations: list[float] = []
    success_durations: list[float] = []
    failure_durations: list[float] = []

    for run in filtered:
        event = str(run.get("event") or "unknown")
        by_event[event] += 1
        status = str(run.get("status") or "").lower()
        conclusion = run.get("conclusion")
        if status != "completed" or conclusion is None:
            in_progress_runs += 1
            continue
        completed_runs += 1
        conclusion_key = str(conclusion).lower()
        by_conclusion[conclusion_key] += 1

        start = _parse_iso(run.get("run_started_at") or run.get("created_at"))
        end = _parse_iso(run.get("updated_at"))
        if start is not None and end is not None and end >= start:
            dur = (end - start).total_seconds()
            all_durations.append(dur)
            if conclusion_key == "success":
                success_durations.append(dur)
            elif conclusion_key in ("failure", "timed_out", "cancelled", "startup_failure"):
                failure_durations.append(dur)

    success_count = by_conclusion.get("success", 0)
    skipped_count = by_conclusion.get("skipped", 0)
    evaluated_runs = completed_runs - skipped_count

    return {
        "source": "github_actions_workflow_runs_api",
        "window_days": window_days,
        "total_runs": len(filtered),
        "completed_runs": completed_runs,
        "in_progress_runs": in_progress_runs,
        "by_conclusion": dict(sorted(by_conclusion.items())),
        "by_event": dict(sorted(by_event.items())),
        "update_success_rate": {
            "numerator": success_count,
            "denominator": evaluated_runs,
            "rate": _round_rate(success_count, evaluated_runs),
            "percent": round(_round_rate(success_count, evaluated_runs) * 100, 2),
        },
        "duration_sec": {
            "all_completed": _summarize_durations(all_durations),
            "success_only": _summarize_durations(success_durations),
            "failure_only": _summarize_durations(failure_durations),
        },
    }


def render_ops_report_markdown(
    actions_metrics: dict[str, Any],
    health_doc: dict[str, Any] | None = None,
) -> str:
    """Render Markdown summary tables for docs/ops-report.md."""
    rate = actions_metrics["update_success_rate"]
    dur_all = actions_metrics["duration_sec"]["all_completed"]
    dur_ok = actions_metrics["duration_sec"]["success_only"]
    dur_fail = actions_metrics["duration_sec"]["failure_only"]

    lines = [
        "# Operational Reliability Report (Anti-Survivorship Bias)",
        "",
        "## 1. GitHub Actions Workflow Runs (True Update Success Rate & Duration)",
        "",
        f"- **Source:** `{actions_metrics['source']}` (includes `success`, `failure`, `cancelled`, `timed_out`)",
        f"- **Window days:** `{actions_metrics.get('window_days') if actions_metrics.get('window_days') is not None else 'all provided'}`",
        f"- **Total runs:** `{actions_metrics['total_runs']}` (completed: `{actions_metrics['completed_runs']}`, in progress: `{actions_metrics['in_progress_runs']}`)",
        f"- **Update Success Rate:** **`{rate['percent']}%`** (`{rate['numerator']}/{rate['denominator']}`, excluding `skipped`)",
        f"- **By conclusion:** `{json.dumps(actions_metrics['by_conclusion'], ensure_ascii=False)}`",
        f"- **By event:** `{json.dumps(actions_metrics['by_event'], ensure_ascii=False)}`",
        "",
        "| Slice | Count | Min (s) | Mean (s) | Median (s) | p95 (s) | Max (s) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, stats in (
        ("All completed", dur_all),
        ("Success only", dur_ok),
        ("Failure/cancelled/timeout", dur_fail),
    ):
        lines.append(
            f"| {label} | {stats['count']} | {stats['min']} | {stats['mean']} | "
            f"{stats['median']} | {stats['p95']} | {stats['max']} |"
        )

    if isinstance(health_doc, dict) and isinstance(health_doc.get("runs"), list):
        runs = health_doc["runs"]
        statuses = Counter(str(r.get("status", "unknown")) for r in runs if isinstance(r, dict))
        latest = health_doc.get("latest") if isinstance(health_doc.get("latest"), dict) else {}
        lines.extend(
            [
                "",
                "## 2. Published Build Quality (`site/health.json` — NOT for Success Rate)",
                "",
                f"> {SURVIVORSHIP_BIAS_NOTE}",
                "",
                f"- **Retained successful builds:** `{len(runs)}` (statuses: `{json.dumps(dict(sorted(statuses.items())), ensure_ascii=False)}`)",
                f"- **Latest build status:** `{latest.get('status', 'n/a')}` at `{latest.get('finished_at', 'n/a')}`",
            ]
        )

    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute true Update Success Rate and Build Duration from GitHub Actions runs.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--actions-runs-json", help="Path to saved GitHub Actions workflow runs JSON.")
    source.add_argument("--repo", help="GitHub repository slug (e.g. owner/repo) to fetch public runs.")
    parser.add_argument("--workflow", default="publish.yml", help="Workflow filename or ID.")
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help=f"Rolling window in days (defaults to {HEALTH_WINDOW_DAYS} for --repo; no filter for --actions-runs-json).",
    )
    parser.add_argument("--health-json", help="Optional path to site/health.json for published build quality section.")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Output format.")
    parser.add_argument("--output", help="Optional output file path.")
    args = parser.parse_args(argv)

    if args.actions_runs_json:
        runs = load_actions_runs_json(args.actions_runs_json)
        window_days = args.days
    else:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        window_days = HEALTH_WINDOW_DAYS if args.days is None else args.days
        runs = fetch_actions_workflow_runs(args.repo, workflow=args.workflow, days=window_days, token=token)

    metrics = analyze_actions_runs(runs, window_days=window_days)
    health_doc = load_health_document(args.health_json) if args.health_json else None

    if args.format == "json":
        payload = {"actions": metrics}
        if health_doc is not None:
            payload["health_summary"] = {
                "retained_builds": len(health_doc.get("runs", [])),
                "latest_status": (health_doc.get("latest") or {}).get("status"),
            }
        output_text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    else:
        output_text = render_ops_report_markdown(metrics, health_doc=health_doc)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_text, encoding="utf-8")
    else:
        print(output_text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
