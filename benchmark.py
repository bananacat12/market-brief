"""Compare BARTpho to lead-1 on a fixed, balanced news snapshot."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from build import FEEDS, read_feed
from summarize import fetch_article, generate, load_model, sentences, source_match, unpack_adapter

PER_MARKET = 20


def main():
    now = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=6) as pool:
        feeds = list(pool.map(read_feed, FEEDS))
    by_url = {}
    for _, rows in feeds:
        for article in rows or []:
            if datetime.fromisoformat(article["published_at"]) <= now:
                by_url.setdefault(article["url"], article)
    ordered = sorted(by_url.values(), key=lambda row: row["published_at"], reverse=True)
    sample = [row for market in ("vn", "us")
              for row in [item for item in ordered if item["market"] == market][:PER_MARKET]]
    if len(sample) < 30 or min(sum(row["market"] == m for row in sample) for m in ("vn", "us")) < 12:
        raise SystemExit("Insufficient VN/US feed coverage for benchmark.")
    with ThreadPoolExecutor(max_workers=8) as pool:
        inputs = list(pool.map(fetch_article, sample))
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        unpack_adapter(root, os.environ["BARTPHO_BUNDLE_KEY"])
        torch, tokenizer, model = load_model(root, os.environ["HF_TOKEN"])
        for row, paragraphs in zip(sample, inputs, strict=True):
            row["body_available"] = bool(paragraphs)
            row["lead1"] = row["bartpho"] = None
            if paragraphs:
                evidence = sentences(paragraphs)
                if evidence:
                    row["lead1"] = source_match(row["title"], evidence[0], evidence)
                    row["bartpho"] = generate(torch, tokenizer, model, paragraphs, row["title"])
            print(row["market"], row["url"], bool(row["lead1"]), bool(row["bartpho"]), flush=True)
    Path("benchmark.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
