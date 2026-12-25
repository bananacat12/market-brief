"""Collect and verify frozen offline evaluation snapshots with gitignored full-text.

Full-text article paragraphs are written strictly to a local gitignored JSONL file
(default: ``eval/local/<dataset_version>/paragraphs.jsonl``). The committed manifest
contains metadata, SHA-256 digests, and recomputed tickers only (no full-text).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import summarize  # noqa: E402
import tickers  # noqa: E402


MANIFEST_SCHEMA_VERSION = "1.0"
REQUIRED_FIELDS = ("url", "title", "publisher", "market", "published_at")
DEFAULT_LOCAL_ROOT = REPO_ROOT / "eval" / "local"
DEFAULT_TICKERS_PATH = REPO_ROOT / "tickers.json"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_paragraphs(paragraphs: list[str]) -> str:
    canonical = json.dumps(paragraphs, ensure_ascii=False, separators=(",", ":"))
    return sha256_text(canonical)


def _sha256_file(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parse_iso_ts(value: str) -> float:
    raw = (value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).timestamp()


def _to_relpath_str(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def classify_fetch_exception(error: Exception) -> tuple[str, int | None]:
    """Classify a fetch exception into a stable error_type and optional HTTP status."""
    status = getattr(getattr(error, "response", None), "status_code", None)
    if isinstance(error, ImportError):
        return "import_error", None
    if isinstance(error, KeyError):
        return "unsupported_host", None
    if isinstance(error, ValueError):
        msg = str(error).casefold()
        if "redirect" in msg:
            return "redirect_error", status
        if "unavailable" in msg or "selector" in msg or "body" in msg:
            return "selector_empty", status
        return "http_error" if status is not None else "selector_empty", status
    if status is not None:
        return "http_error", status
    return "timeout_or_network", None


def load_input_records(path: Path) -> list[dict]:
    """Load article records from summary-cache.json, bulletin.json, JSON list, or JSONL."""
    if path.suffix.lower() == ".jsonl":
        records: list[dict] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                records.append(json.loads(line))
        return records

    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [dict(item) for item in data]
    if isinstance(data, dict):
        articles = data.get("articles")
        if isinstance(articles, dict):
            rows: list[dict] = []
            for market, items in articles.items():
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            row = dict(item)
                            row.setdefault("market", market)
                            rows.append(row)
            return rows
        return [dict(item) for item in data.values() if isinstance(item, dict)]
    raise ValueError(f"Unsupported input format in {path}")


def _normalize_record(raw: dict) -> dict:
    # Deliberately ignore any stale `tickers` field from input cache/bulletin.
    record = {k: v for k, v in raw.items() if k != "tickers"}
    for field in REQUIRED_FIELDS:
        val = record.get(field)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"Record missing required field '{field}': {raw.get('url')}")
    return {
        "article_id": record.get("article_id"),
        "url": record["url"].strip(),
        "title": record["title"].strip(),
        "publisher": record["publisher"].strip(),
        "market": record["market"].strip().lower(),
        "published_at": record["published_at"].strip(),
        "summary": record.get("summary") if isinstance(record.get("summary"), str) else None,
    }


def _assign_article_ids(records: list[dict]) -> list[str]:
    counts: dict[tuple[str, str], int] = {}
    ids: list[str] = []
    used: set[str] = set()
    for rec in records:
        existing = rec.get("article_id")
        if isinstance(existing, str) and existing.strip() and existing.strip() not in used:
            art_id = existing.strip()
        else:
            dt = datetime.fromtimestamp(_parse_iso_ts(rec["published_at"]), tz=timezone.utc)
            prefix = (rec["market"], dt.strftime("%Y%m%d"))
            idx = counts.get(prefix, 0) + 1
            while True:
                cand = f"{prefix[0]}-{prefix[1]}-{idx:02d}"
                if cand not in used:
                    break
                idx += 1
            counts[prefix] = idx
            art_id = cand
        used.add(art_id)
        ids.append(art_id)
    return ids


def _fetch_one(url: str, fetcher: Callable[[str], list[str]]) -> tuple[list[str] | None, str, int | None, str | None]:
    try:
        paragraphs = fetcher(url)
    except Exception as error:
        err_type, status = classify_fetch_exception(error)
        return None, "error", status, err_type
    if not isinstance(paragraphs, list) or not paragraphs:
        return None, "error", None, "selector_empty"
    cleaned = [str(p).strip() for p in paragraphs if isinstance(p, str) and str(p).strip()]
    if not cleaned:
        return None, "error", None, "selector_empty"
    return cleaned, "ok", 200, None


def collect_snapshot(
    records: list[dict],
    dataset_version: str,
    manifest_out: Path,
    local_dir: Path | None = None,
    *,
    fetch: bool = True,
    fetcher: Callable[[str], list[str]] | None = None,
    max_workers: int = 6,
    registry: list[dict] | None = None,
    tickers_path: Path | None = None,
) -> dict:
    """Build a metadata-only manifest and store full-text paragraphs in local_dir."""
    if not dataset_version or not dataset_version.strip():
        raise ValueError("dataset_version must be non-empty")

    resolved_tickers_path = Path(tickers_path) if tickers_path is not None else DEFAULT_TICKERS_PATH
    loaded_registry = registry if registry is not None else tickers.load_registry(resolved_tickers_path)
    registry_sha256 = _sha256_file(resolved_tickers_path)

    deduped: dict[str, dict] = {}
    for raw in records:
        norm = _normalize_record(raw)
        deduped.setdefault(norm["url"], norm)

    ordered = sorted(
        deduped.values(),
        key=lambda r: (-_parse_iso_ts(r["published_at"]), r["url"]),
    )
    article_ids = _assign_article_ids(ordered)

    resolved_local_dir = Path(local_dir) if local_dir is not None else (DEFAULT_LOCAL_ROOT / dataset_version)
    local_paragraphs_path = resolved_local_dir / "paragraphs.jsonl"

    active_fetcher = fetcher if fetcher is not None else summarize.article_paragraphs
    fetch_results: list[tuple[list[str] | None, str, int | None, str | None]]
    if fetch and ordered:
        workers = max(1, min(max_workers, len(ordered)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fetch_results = list(pool.map(lambda r: _fetch_one(r["url"], active_fetcher), ordered))
    else:
        fetch_results = [(None, "skipped", None, None) for _ in ordered]

    created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    manifest_items: list[dict] = []
    local_rows: list[dict] = []

    by_status: dict[str, int] = {}
    by_market_publisher: dict[str, int] = {}
    for art_id, rec, (paragraphs, fetch_status, http_status, error_type) in zip(
        article_ids, ordered, fetch_results, strict=True
    ):
        url_sha = sha256_text(rec["url"])
        tks_title = tickers.tag_article(
            {"title": rec["title"], "market": rec["market"], "summary": None},
            loaded_registry,
        )
        tks_title_summary = tickers.tag_article(
            {"title": rec["title"], "market": rec["market"], "summary": rec["summary"]},
            loaded_registry,
        )

        para_sha: str | None = None
        para_count = 0
        if paragraphs is not None:
            para_sha = sha256_paragraphs(paragraphs)
            para_count = len(paragraphs)
            local_rows.append(
                {
                    "url": rec["url"],
                    "url_sha256": url_sha,
                    "paragraphs_sha256": para_sha,
                    "paragraph_count": para_count,
                    "paragraphs": paragraphs,
                    "fetched_at": created_at,
                }
            )

        by_status[fetch_status] = by_status.get(fetch_status, 0) + 1
        mp_key = f"{rec['market']}:{rec['publisher']}"
        by_market_publisher[mp_key] = by_market_publisher.get(mp_key, 0) + 1

        manifest_items.append(
            {
                "article_id": art_id,
                "url": rec["url"],
                "url_sha256": url_sha,
                "title": rec["title"],
                "publisher": rec["publisher"],
                "market": rec["market"],
                "published_at": rec["published_at"],
                "tickers_from_title": tks_title,
                "tickers_from_title_summary": tks_title_summary,
                "fetch_status": fetch_status,
                "http_status": http_status,
                "error_type": error_type,
                "paragraph_count": para_count,
                "paragraphs_sha256": para_sha,
            }
        )

    if fetch and local_rows:
        resolved_local_dir.mkdir(parents=True, exist_ok=True)
        local_content = "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in local_rows
        )
        local_paragraphs_path.write_text(local_content, encoding="utf-8")

    items_canonical = json.dumps(manifest_items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "dataset_version": dataset_version,
        "created_at": created_at,
        "tickers_version": tickers.TICKERS_VERSION,
        "tickers_registry_sha256": registry_sha256,
        "summary_revision": summarize.SUMMARY_REVISION,
        "data_selectors": dict(summarize.DATA_SELECTORS),
        "local_fulltext_relpath": _to_relpath_str(local_paragraphs_path),
        "counts": {
            "total": len(manifest_items),
            "by_fetch_status": dict(sorted(by_status.items())),
            "by_market_publisher": dict(sorted(by_market_publisher.items())),
        },
        "items_sha256": sha256_text(items_canonical),
        "items": manifest_items,
    }

    manifest_out = Path(manifest_out)
    manifest_out.parent.mkdir(parents=True, exist_ok=True)
    manifest_out.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def verify_local_snapshot(
    manifest_path: Path,
    local_paragraphs_path: Path | None = None,
) -> dict:
    """Verify local paragraphs.jsonl integrity against SHA-256 digests in manifest."""
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if local_paragraphs_path is None:
        rel = manifest.get("local_fulltext_relpath")
        if not rel:
            return {"ok": False, "checked": 0, "missing": ["<local_fulltext_relpath>"], "mismatched": []}
        cand = Path(rel)
        local_paragraphs_path = cand if cand.is_absolute() else (REPO_ROOT / cand)
    else:
        local_paragraphs_path = Path(local_paragraphs_path)

    local_by_url: dict[str, list[str]] = {}
    if local_paragraphs_path.exists():
        for line in local_paragraphs_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if isinstance(row.get("url"), str) and isinstance(row.get("paragraphs"), list):
                local_by_url[row["url"]] = row["paragraphs"]

    checked = 0
    missing: list[str] = []
    mismatched: list[str] = []
    for item in manifest.get("items", []):
        if item.get("fetch_status") != "ok":
            continue
        checked += 1
        url = item["url"]
        expected_sha = item.get("paragraphs_sha256")
        if url not in local_by_url:
            missing.append(url)
            continue
        actual_sha = sha256_paragraphs(local_by_url[url])
        if actual_sha != expected_sha:
            mismatched.append(url)

    return {
        "ok": not missing and not mismatched,
        "checked": checked,
        "missing": missing,
        "mismatched": mismatched,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect a frozen snapshot (metadata manifest + gitignored local full-text)."
    )
    parser.add_argument("--input", type=Path, help="Input JSON/JSONL file (cache, bulletin, list, or jsonl).")
    parser.add_argument("--dataset-version", type=str, help="Dataset version label (e.g. dev-20261225).")
    parser.add_argument("--manifest-out", type=Path, help="Output path for metadata-only manifest JSON.")
    parser.add_argument("--local-dir", type=Path, default=None, help="Directory for gitignored paragraphs.jsonl.")
    parser.add_argument("--no-fetch", action="store_true", help="Skip live fetching; write metadata only.")
    parser.add_argument("--max-workers", type=int, default=6)
    parser.add_argument("--verify", action="store_true", help="Verify an existing manifest against local paragraphs.")
    args = parser.parse_args(argv)

    if args.verify:
        if args.manifest_out is None:
            parser.error("--verify requires --manifest-out")
        local_path = (args.local_dir / "paragraphs.jsonl") if args.local_dir else None
        result = verify_local_snapshot(args.manifest_out, local_path)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1

    if args.input is None or not args.dataset_version or args.manifest_out is None:
        parser.error("--input, --dataset-version, and --manifest-out are required (unless using --verify)")

    records = load_input_records(args.input)
    manifest = collect_snapshot(
        records,
        args.dataset_version,
        args.manifest_out,
        args.local_dir,
        fetch=not args.no_fetch,
        max_workers=args.max_workers,
    )
    print(
        f"Snapshot {manifest['dataset_version']}: total={manifest['counts']['total']}, "
        f"tickers_version={manifest['tickers_version']}, "
        f"fetch_status={manifest['counts']['by_fetch_status']}"
    )
    print(f"Manifest: {args.manifest_out}")
    if not args.no_fetch:
        print(f"Local full-text (gitignored): {manifest['local_fulltext_relpath']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
