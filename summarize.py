"""Generate BARTpho candidates and publish only complete, source-matched excerpts."""

from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from unicodedata import normalize
from urllib.parse import urlsplit
from zipfile import ZipFile


SUMMARY_REVISION = "bartpho-lora-evidence-v2"
RECHECK_INTERVAL = timedelta(hours=6)
MAX_EXCERPT_WORDS = 25
MAX_SENTENCE_CANDIDATES = 12
ADAPTER_BUNDLE = Path(__file__).parent / "model" / "bartpho.enc"
ADAPTER_CONTEXT = b"market-brief adapter v1"
DATA_SELECTORS = {
    "vneconomy.vn": ".article-layout.main-detail-page p",
    "vnexpress.net": "article.fck_detail p.Normal",
}
SENTENCE_END = re.compile(r"(?<=[.!?…])(?=\s+[\w“‘])")
NUMERIC = re.compile(
    r"\d|\b(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|trăm|nghìn|ngàn|triệu|tỷ|tỉ)"
    r"(?:\s+(?:mươi|trăm|nghìn|ngàn|triệu|tỷ|tỉ|rưỡi|linh|lẻ|một|hai|ba|bốn|năm|sáu|bảy|tám|chín))*"
    r"\s+(?:phần trăm|điểm cơ bản|điểm|tỷ|tỉ|triệu|nghìn|ngàn|đồng|đô la|usd|cổ phiếu|phiên|tháng|năm|quý)\b",
    re.I,
)
ANAPHORA = re.compile(
    r"^(?:chỉ số này|cổ phiếu này|công ty này|tập đoàn này|điều này|mức này|"
    r"con số này|theo đó|tuy nhiên|trong khi đó|riêng trong|đây là|như vậy)\b", re.I
)
MARKET_SUBJECT = re.compile(
    r"(?:\bVN[ -]?Index\b|\bVN30(?:-Index)?\b|\bHNX(?:-Index)?\b|\bUPCoM\b|"
    r"\bS\s*&\s*P\s*500\b|\bNasdaq\b|\bDow Jones\b|"
    r"\bNvidia\b|\bApple\b|\bTesla\b|\bMicrosoft\b|\bAlphabet\b|\bAmazon\b|"
    r"\bBroadcom\b|\bIntel\b|\bMicron\b|\bAMD\b|\bOracle\b|"
    r"\bPalantir\b|\bBerkshire\b|\b(?:cổ phiếu|mã)\s+(?-i:[A-Z]{2,5})\b|"
    r"\bkhối ngoại\b|\b(?:sàn|chỉ số)\s+HoSE\b)",
    re.I,
)


def clean(text):
    return " ".join(normalize("NFKC", text).split())


def sentence_key(text):
    return clean(text).rstrip(".!?…").strip().casefold()


def sentences(paragraphs):
    return [sentence.strip() for p in paragraphs for sentence in SENTENCE_END.split(clean(p)) if sentence.strip()]


def complete(text):
    return text.endswith((".", "!", "?")) and not text.endswith("...")


def has_numeric_claim(text):
    return NUMERIC.search(MARKET_SUBJECT.sub("", text)) is not None


def source_match(title, prediction, evidence):
    """Reject all excerpts from a candidate if any numeric claim lacks a whole matching source sentence."""
    originals = {sentence_key(s): s for s in evidence if complete(s)}
    title_key = sentence_key(title)
    selected = None
    for claim in sentences([prediction]):
        original = originals.get(sentence_key(claim))
        if has_numeric_claim(claim) and (not original or ANAPHORA.match(original) or not MARKET_SUBJECT.search(original)):
            return None
        if (selected is None and original and sentence_key(original) != title_key
                and not ANAPHORA.match(original) and 8 <= len(original.split()) <= MAX_EXCERPT_WORDS):
            selected = original
    return selected


def article_paragraphs(url):
    import requests
    from bs4 import BeautifulSoup

    host = urlsplit(url).hostname
    selector = DATA_SELECTORS[host]
    with requests.get(url, timeout=(5, 8), stream=True) as response:
        response.raise_for_status()
        final = urlsplit(response.url)
        if final.scheme != "https" or final.hostname not in (host, f"www.{host}"):
            raise ValueError("Unexpected publisher redirect")
        body = bytearray()
        for chunk in response.iter_content(65_536):
            body.extend(chunk)
            if len(body) > 3_000_000:
                raise ValueError("Article exceeds download limit")
    document = BeautifulSoup(bytes(body), "html.parser")
    lead = document.select_one('meta[property="og:description"]')
    paragraphs = [clean(p.get_text(" ", strip=True)) for p in document.select(selector)]
    if len(paragraphs) < 2:
        raise ValueError("Article body unavailable")
    if lead and lead.get("content"):
        paragraphs.insert(0, clean(lead["content"]))
    return list(dict.fromkeys(p for p in paragraphs if p))


def fetch_article(article):
    try:
        return article_paragraphs(article["url"])
    except (ImportError, KeyError, ValueError, OSError):
        print(f'Article could not be fetched: {article["url"]}')
        return None


def load_model(adapter, token):
    import torch
    from peft import PeftModel
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    torch.set_num_threads(min(4, len(os.sched_getaffinity(0))) if hasattr(os, "sched_getaffinity") else 4)
    tokenizer = AutoTokenizer.from_pretrained(adapter, local_files_only=True)
    base = AutoModelForSeq2SeqLM.from_pretrained(
        "vinai/bartpho-syllable", revision="36eee8b4d648dd99da56462edcda3c5c97f7f3de",
        token=token, use_safetensors=False, trust_remote_code=False,
    )
    return torch, tokenizer, PeftModel.from_pretrained(base, adapter).eval()


def unpack_adapter(root, key):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    blob = ADAPTER_BUNDLE.read_bytes()
    archive = AESGCM(b64decode(key, validate=True)).decrypt(blob[:12], blob[12:], ADAPTER_CONTEXT)
    with ZipFile(BytesIO(archive)) as source:
        for name in ("adapter_config.json", "adapter_model.safetensors", "tokenizer_config.json",
                     "dict.txt", "sentencepiece.bpe.model"):
            (root / name).write_bytes(source.read(name))


def generate(torch, tokenizer, model, paragraphs, title):
    from transformers.modeling_outputs import BaseModelOutput

    evidence = []
    for sentence in sentences(paragraphs):
        proposed = " ".join([*evidence, sentence])
        if len(tokenizer.encode(proposed, verbose=False)) > 1024:
            break
        evidence.append(sentence)
    candidates = list(dict.fromkeys(
        sentence for sentence in evidence if source_match(title, sentence, evidence)
    ))[:MAX_SENTENCE_CANDIDATES]
    if not candidates:
        return None
    inputs = tokenizer(" ".join(evidence), return_tensors="pt", return_token_type_ids=False)
    targets = tokenizer(text_target=candidates, padding=True, return_tensors="pt", return_token_type_ids=False)
    labels = targets["input_ids"].masked_fill(targets["attention_mask"] == 0, -100)
    batch_size = len(candidates)

    # Score source sentences with the fine-tuned decoder. This constrains the
    # output space to complete sentences with verifiable source context.
    with torch.inference_mode():
        encoded = model.get_encoder()(**inputs, return_dict=True)
        encoder_outputs = BaseModelOutput(last_hidden_state=encoded.last_hidden_state.expand(batch_size, -1, -1))
        logits = model(
            encoder_outputs=encoder_outputs,
            attention_mask=inputs["attention_mask"].expand(batch_size, -1),
            labels=labels, use_cache=False,
        ).logits
        log_probs = logits.log_softmax(dim=-1).gather(-1, targets["input_ids"].unsqueeze(-1)).squeeze(-1)
        mask = targets["attention_mask"].bool()
        scores = log_probs.masked_fill(~mask, 0).sum(dim=-1) / mask.sum(dim=-1)
        valid_scores = torch.where(torch.isfinite(scores), scores, float("-inf"))
        if not torch.isfinite(valid_scores).any():
            return None
        return candidates[valid_scores.argmax().item()]


def install_cpu_inference():
    env = os.environ.copy()
    env.pop("HF_TOKEN", None)
    env.pop("BARTPHO_BUNDLE_KEY", None)
    pip = [sys.executable, "-m", "pip", "install"]
    subprocess.run([*pip, "--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.10.0"],
                   env=env, check=True, timeout=180)
    requirements = Path(__file__).with_name("requirements-inference.txt")
    subprocess.run([*pip, "-r", str(requirements)], env=env, check=True, timeout=180)


def summarize_articles(markets, prior_by_url, now):
    """Run inference once per article URL and periodically validate its saved evidence."""
    pending = []
    retained = []
    for articles in markets.values():
        for article in articles:
            prior = dict(prior_by_url.get(article["url"], {}))
            for key in ("summary", "summary_revision", "summary_checked_at", "summary_to_recheck", "summary_retry_at"):
                article.pop(key, None)
            if prior.get("summary_revision"):
                article["summary_revision"] = prior["summary_revision"]
                if prior["title"] != article["title"] or prior["published_at"] != article["published_at"]:
                    continue
                for key in ("summary", "summary_checked_at", "summary_to_recheck"):
                    if key in prior:
                        article[key] = prior[key]
                candidate = prior.get("summary") or prior.get("summary_to_recheck")
                checked_at = prior.get("summary_checked_at")
                if candidate and (not checked_at or now - datetime.fromisoformat(checked_at) >= RECHECK_INTERVAL):
                    retained.append((article, candidate))
                continue
            retry_at = prior.get("summary_retry_at")
            if retry_at and now < datetime.fromisoformat(retry_at):
                article["summary_retry_at"] = retry_at
            else:
                pending.append(article)

    if retained:
        with ThreadPoolExecutor(max_workers=6) as pool:
            fetched = pool.map(fetch_article, (article for article, _ in retained))
            for (article, candidate), paragraphs in zip(retained, fetched, strict=True):
                article["summary_checked_at"] = now.isoformat()
                article.pop("summary_to_recheck", None)
                article["summary"] = None
                if paragraphs and source_match(article["title"], candidate, sentences(paragraphs)) == candidate:
                    article["summary"] = candidate
                elif not paragraphs:
                    article["summary_to_recheck"] = candidate

    token, key = os.environ.get("HF_TOKEN"), os.environ.get("BARTPHO_BUNDLE_KEY")
    if not pending:
        print("No unprocessed articles; BARTpho skipped.")
        return
    if not token or not key:
        print("BARTpho credentials unavailable; fresh articles use headline links.")
        return
    work = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for article, paragraphs in zip(pending, pool.map(fetch_article, pending), strict=True):
            if paragraphs:
                work.append((article, paragraphs))
            else:
                article["summary_retry_at"] = (now + RECHECK_INTERVAL).isoformat()
    if not work:
        print("No usable body for unprocessed articles; BARTpho skipped.")
        return
    if os.environ.get("MARKET_BRIEF_INSTALL_INFERENCE") == "1":
        install_cpu_inference()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        unpack_adapter(root, key)
        torch, tokenizer, model = load_model(root, token)
        accepted = 0
        for article, paragraphs in work:
            article["summary_revision"] = SUMMARY_REVISION
            article["summary_checked_at"] = now.isoformat()
            try:
                article["summary"] = generate(torch, tokenizer, model, paragraphs, article["title"])
            except (RuntimeError, ValueError) as error:
                print(f'Inference failed ({type(error).__name__}): {article["url"]}')
                continue
            accepted += bool(article["summary"])
        print(f"BARTpho completed: {accepted} verified summaries out of {len(work)} candidates.")
