"""Deterministic, evidence-based ticker tagging for VN/US market-brief articles."""

from collections import Counter
import json
from pathlib import Path
import re
from unicodedata import normalize


TICKERS_VERSION = "v2"
VALID_EXCHANGES = {
    "vn": {"HOSE", "HNX", "UPCOM"},
    "us": {"NASDAQ", "NYSE", "AMEX"},
}
EXCHANGE_ALIASES = {
    "HOSE": "HOSE",
    "HSX": "HOSE",
    "HNX": "HNX",
    "UPCOM": "UPCOM",
    "NASDAQ": "NASDAQ",
    "NYSE": "NYSE",
    "AMEX": "AMEX",
}
SYMBOL_RE = re.compile(r"^[A-Z0-9]{1,6}$")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
MAJOR_CLAUSE_SPLIT = re.compile(r"[;—–]")
TICKER_TOKEN_RE = re.compile(r"^[A-Z0-9]{2,6}$")
EXCHANGE_PREFIX_RE = re.compile(
    r"(?<!\w)(?P<exchange>(?i:HOSE|HSX|HNX|UPCoM|NASDAQ|NYSE|AMEX))\s*:\s*(?P<symbol>[A-Z0-9]{1,6})(?!\w)"
)
DOLLAR_SYMBOL_RE = re.compile(r"(?<![\w$])\$(?P<symbol>[A-Z0-9]{1,6})(?!\w)")
PREFIX_STOCK_CONTEXT = re.compile(
    r"(?<!\w)(?:mã\s+cổ\s+phiếu|mã\s+ck|cổ\s+phiếu|mã|cp|doanh\s+nghiệp|tập\s+đoàn|ctcp|công\s+ty)"
    r"(?:\s+(?-i:[A-Z0-9]{2,6})\s*(?:,|/|và|&))*\s*$",
    re.I,
)
PREFIX_ENUM_STOCK_CONTEXT = re.compile(
    r"(?<!\w)(?:mã\s+cổ\s+phiếu|mã\s+ck|cổ\s+phiếu|các\s+mã)\b[^.;:—–]{0,80}?"
    r"\b(?:gồm(?:\s+có)?|bao\s+gồm|như|kể\s+đến|đơn\s+cử)(?:\s*:\s*|\s+)"
    r"(?:(?-i:[A-Z0-9]{2,6})\s*(?:,|/|&|\bvà\b)\s*)*$",
    re.I,
)
SUFFIX_STOCK_CONTEXT = re.compile(
    r"^(?:\s*(?:,|/|và|&)\s*(?-i:[A-Z0-9]{2,6}))*\s+"
    r"(?:(?:cùng|đều|cũng)\s+)?(?:"
    r"nằm\s+trong\s+nhóm\s+(?:cổ\s+phiếu|hỗ\s+trợ\s+chỉ\s+số|dẫn\s+dắt(?:\s+(?:chỉ\s+số|thị\s+trường))?|"
    r"kéo\s+(?:tăng|giảm|chỉ\s+số)|gây\s+áp\s+lực|hút\s+(?:tiền|dòng\s+tiền)|được\s+mua\s+ròng|bị\s+bán\s+ròng)|"
    r"hỗ\s+trợ\s+chỉ\s+số|dẫn\s+dắt\s+(?:chỉ\s+số|thị\s+trường)|"
    r"là\s+cổ\s+phiếu|cổ\s+phiếu|"
    r"(?:được|bị)\s+(?:kéo\s+(?:lên|tăng|xanh|trần|giá|chỉ\s+số)|đạp(?:\s+(?:sàn|giảm|đỏ|mạnh))?|"
    r"bán\s+tháo|bán\s+mạnh|bán\s+ròng|mua\s+ròng|gom\s+mạnh|xả(?:\s+(?:mạnh|hàng))?|chốt\s+lời|bắt\s+đáy)|"
    r"tăng\s+trần|giảm\s+sàn|tăng|giảm|đóng\s+cửa|mở\s+cửa|"
    r"bán\s+ròng|mua\s+ròng|chốt\s+lời|bắt\s+đáy|điều\s+chỉnh|"
    r"lập\s+đỉnh|lập\s+đáy|phục\s+hồi|bị\s+xả|chia\s+cổ\s+tức|"
    r"báo\s+lãi|báo\s+lỗ|công\s+bố)\b",
    re.I,
)
AMBIGUOUS_ALIAS_PREFIX = re.compile(
    r"(?<!\w)(?:mã\s+cổ\s+phiếu|cổ\s+phiếu|tập\s+đoàn|công\s+ty|hãng|ông\s+lớn)\s*$",
    re.I,
)
AMBIGUOUS_ALIAS_SUFFIX = re.compile(
    r"^\s+(?:inc\.?|corp\.?|corporation|platforms|"
    r"(?:tăng|giảm|mất|phục\s+hồi)\s+(?:\w+\s+){0,4}(?:vốn\s+hóa|cổ\s+phiếu|doanh\s+thu|lợi\s+nhuận)|"
    r"báo\s+lãi|báo\s+lỗ|công\s+bố\s+(?:kết\s+quả|doanh\s+thu|lợi\s+nhuận))\b",
    re.I,
)
AMBIGUOUS_ALIAS_NEGATIVE_PREFIX = re.compile(
    r"(?<!\w)(?:rừng|sông|du\s+lịch|quả|trái|nước\s+ép|mứt|táo|thẻ)\s*$",
    re.I,
)


def clean_text(text):
    return " ".join(normalize("NFKC", text).split())


def validate_registry(entries):
    if not isinstance(entries, list) or not entries:
        raise ValueError("Ticker registry must be a non-empty list")
    seen_keys = set()
    validated = []
    for index, raw in enumerate(entries):
        if not isinstance(raw, dict):
            raise ValueError(f"Registry entry #{index} must be an object")
        for field in ("key", "market", "symbol", "exchange", "name"):
            value = raw.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Registry entry #{index} is missing required field '{field}'")
        market = raw["market"].strip().lower()
        symbol = raw["symbol"].strip()
        exchange = raw["exchange"].strip().upper()
        key = raw["key"].strip()
        if market not in VALID_EXCHANGES:
            raise ValueError(f"Invalid market '{market}' in registry entry '{key}'")
        if not SYMBOL_RE.match(symbol):
            raise ValueError(f"Invalid symbol '{symbol}' in registry entry '{key}'")
        if exchange not in VALID_EXCHANGES[market]:
            raise ValueError(f"Exchange '{exchange}' does not match market '{market}' in '{key}'")
        expected_key = f"{market}:{symbol}"
        if key != expected_key:
            raise ValueError(f"Registry key '{key}' does not match '{expected_key}'")
        if key in seen_keys:
            raise ValueError(f"Duplicate registry key '{key}'")
        seen_keys.add(key)

        aliases = raw.get("aliases", [])
        ambiguous_aliases = raw.get("ambiguous_aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(a, str) and a.strip() for a in aliases):
            raise ValueError(f"Invalid 'aliases' in registry entry '{key}'")
        if not isinstance(ambiguous_aliases, list) or not all(
            isinstance(a, str) and a.strip() for a in ambiguous_aliases
        ):
            raise ValueError(f"Invalid 'ambiguous_aliases' in registry entry '{key}'")
        ambiguous_symbol = raw.get("ambiguous_symbol", len(symbol) <= 3)
        if not isinstance(ambiguous_symbol, bool):
            raise ValueError(f"Invalid 'ambiguous_symbol' in registry entry '{key}'")

        item = {
            "key": key,
            "market": market,
            "symbol": symbol,
            "exchange": exchange,
            "name": raw["name"].strip(),
            "aliases": [clean_text(a) for a in aliases],
            "ambiguous_symbol": ambiguous_symbol,
            "ambiguous_aliases": [clean_text(a) for a in ambiguous_aliases],
        }
        for optional in ("full_name", "verification_url"):
            if isinstance(raw.get(optional), str) and raw[optional].strip():
                item[optional] = raw[optional].strip()
        validated.append(item)
    return validated


def load_registry(path=None):
    target = Path(path) if path is not None else Path(__file__).with_name("tickers.json")
    data = json.loads(target.read_text(encoding="utf-8"))
    return validate_registry(data)


def _phrase_pattern(phrase):
    return re.compile(rf"(?<!\w){re.escape(phrase)}(?!\w)", re.I)


def _compile_registry(registry):
    symbol_counts = Counter(entry["symbol"] for entry in registry)
    compiled = []
    for entry in registry:
        compiled.append({
            "entry": entry,
            "duplicate_symbol": symbol_counts[entry["symbol"]] > 1,
            "symbol_re": re.compile(rf"(?<!\w){re.escape(entry['symbol'])}(?!\w)"),
            "alias_res": [_phrase_pattern(a) for a in entry["aliases"]],
            "ambiguous_alias_res": [_phrase_pattern(a) for a in entry["ambiguous_aliases"]],
        })
    return compiled


def _split_clauses(segment):
    """Split clauses while keeping commas that separate uppercase ticker tokens (e.g. 'FPT, HPG và VCB')."""
    clauses = []
    for part in MAJOR_CLAUSE_SPLIT.split(segment):
        start = 0
        for idx, ch in enumerate(part):
            if ch != ",":
                continue
            left_tokens = part[start:idx].rstrip().split()
            right_tokens = part[idx + 1 :].lstrip().split()
            left_word = left_tokens[-1].lstrip("(") if left_tokens else ""
            right_word = right_tokens[0].rstrip(",.;:)") if right_tokens else ""
            if TICKER_TOKEN_RE.match(left_word) and TICKER_TOKEN_RE.match(right_word):
                continue
            chunk = part[start:idx]
            if chunk.strip():
                clauses.append(chunk)
            start = idx + 1
        tail = part[start:]
        if tail.strip():
            clauses.append(tail)
    return clauses


def _match_segment(segment, article_market, compiled, by_symbol, matched):
    # 1. Exchange-prefixed symbols (e.g. HOSE: FPT, NASDAQ: NVDA).
    # Allowed cross-market when exchange matches; always mask the span so a
    # wrong exchange prefix blocks bare-symbol fallback at this position.
    chars = list(segment)
    for hit in EXCHANGE_PREFIX_RE.finditer(segment):
        exch = EXCHANGE_ALIASES[hit.group("exchange").upper()]
        sym = hit.group("symbol")
        for item in by_symbol.get(sym, ()):
            if item["entry"]["exchange"] == exch:
                matched.add(item["entry"]["key"])
        for i in range(hit.start(), hit.end()):
            chars[i] = " "
    cleaned = "".join(chars)

    # 2. Match per clause so financial context in another clause cannot leak in.
    for clause in _split_clauses(cleaned):
        # Explicit $TICKER (constrained to article market; skip if symbol is duplicated across markets).
        for hit in DOLLAR_SYMBOL_RE.finditer(clause):
            sym = hit.group("symbol")
            candidates = by_symbol.get(sym, ())
            if len(candidates) == 1 and candidates[0]["entry"]["market"] == article_market:
                matched.add(candidates[0]["entry"]["key"])

        for item in compiled:
            entry = item["entry"]
            key = entry["key"]
            same_market = entry["market"] == article_market

            # 3. Unambiguous company aliases (allowed cross-market per spec).
            if any(pat.search(clause) for pat in item["alias_res"]):
                matched.add(key)
                continue

            # Ambiguous aliases and bare symbols MUST match the article's market.
            if not same_market:
                continue

            # 4. Ambiguous company aliases (e.g. Apple, Amazon, Meta).
            for pat in item["ambiguous_alias_res"]:
                for hit in pat.finditer(clause):
                    before = clause[: hit.start()]
                    after = clause[hit.end() :]
                    if AMBIGUOUS_ALIAS_NEGATIVE_PREFIX.search(before):
                        continue
                    if AMBIGUOUS_ALIAS_PREFIX.search(before) or AMBIGUOUS_ALIAS_SUFFIX.search(after):
                        matched.add(key)
                        break
                if key in matched:
                    break

            # 5. Bare uppercase ticker symbols.
            # Never match duplicate cross-market symbols without exchange/company name.
            if item["duplicate_symbol"]:
                continue
            for hit in item["symbol_re"].finditer(clause):
                if not entry["ambiguous_symbol"] and len(entry["symbol"]) >= 4:
                    matched.add(key)
                    break
                before = clause[: hit.start()]
                after = clause[hit.end() :]
                if (
                    PREFIX_STOCK_CONTEXT.search(before)
                    or PREFIX_ENUM_STOCK_CONTEXT.search(before)
                    or SUFFIX_STOCK_CONTEXT.search(after)
                ):
                    matched.add(key)
                    break


def tag_article(article, registry):
    """Return sorted canonical ticker keys supported by title or verified summary."""
    compiled = _compile_registry(registry)
    by_symbol = {}
    for item in compiled:
        by_symbol.setdefault(item["entry"]["symbol"], []).append(item)

    article_market = (article.get("market") or "").strip().lower()
    matched = set()
    sources = [article.get("title")]
    summary = article.get("summary")
    if isinstance(summary, str) and summary.strip():
        sources.append(summary)

    for raw_text in sources:
        if not isinstance(raw_text, str) or not raw_text.strip():
            continue
        text = clean_text(raw_text)
        for sentence in SENTENCE_SPLIT.split(text):
            if sentence.strip():
                _match_segment(sentence, article_market, compiled, by_symbol, matched)

    return sorted(matched)


def tag_articles(articles_by_market, registry):
    """Attach a fresh `tickers` list to new public article objects without mutating inputs."""
    compiled = _compile_registry(registry)
    by_symbol = {}
    for item in compiled:
        by_symbol.setdefault(item["entry"]["symbol"], []).append(item)

    def _tag_one(article, default_market):
        article_market = (article.get("market") or default_market or "").strip().lower()
        matched = set()
        sources = [article.get("title")]
        summary = article.get("summary")
        if isinstance(summary, str) and summary.strip():
            sources.append(summary)
        for raw_text in sources:
            if not isinstance(raw_text, str) or not raw_text.strip():
                continue
            text = clean_text(raw_text)
            for sentence in SENTENCE_SPLIT.split(text):
                if sentence.strip():
                    _match_segment(sentence, article_market, compiled, by_symbol, matched)
        return dict(article, tickers=sorted(matched))

    return {
        market: [_tag_one(item, market) for item in items]
        for market, items in articles_by_market.items()
    }
