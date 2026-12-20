"""Compare BARTpho to lead-1 on a fixed, balanced news snapshot."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from summarize import fetch_article, generate, load_model, sentences, source_match, unpack_adapter

PER_MARKET = 20


def main():
    sample = json.loads(Path("benchmark-sample.json").read_text(encoding="utf-8"))
    for market in ("vn", "us"):
        assert sum(row["market"] == market for row in sample) == PER_MARKET
    assert len({row["url"] for row in sample}) == len(sample)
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
                    row["lead_reference"] = " ".join(evidence[:2])
                    row["lead1"] = source_match(row["title"], evidence[0], evidence)
                    row["bartpho"] = generate(torch, tokenizer, model, paragraphs, row["title"])
            print(row["market"], row["url"], bool(row["lead1"]), bool(row["bartpho"]), flush=True)
    Path("benchmark.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
