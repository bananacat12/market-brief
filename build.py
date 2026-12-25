from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import escape, unescape
from pathlib import Path
from tempfile import NamedTemporaryFile
import threading
from time import monotonic
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
import json
import os
import re
import ops
from summarize import summarize_articles
from tickers import load_registry, tag_articles


DEFAULT_SITE = Path(__file__).parent / "site"
SITE = DEFAULT_SITE
TEMPLATE = Path(__file__).parent / "template.html"
STATE = SITE / "bulletin.json"
TICKERS_STATE = SITE / "tickers.json"
HEALTH_STATE = SITE / "health.json"
SUMMARY_CACHE = SITE.parent / "summary-cache.json"
CACHE_EXCLUDED_FIELDS = frozenset({"tickers"})
PLACEHOLDER_RE = re.compile(r"\{\{[^{}]*\}\}")
_LAST_FEED_ERROR = threading.local()
LOCAL_TIME = timezone(timedelta(hours=7))
FEEDS = (
    ("VnEconomy", "https://vneconomy.vn/chung-khoan.rss", "stocks"),
    ("VnEconomy", "https://vneconomy.vn/kinh-te-the-gioi.rss", "world"),
    ("VnExpress", "https://vnexpress.net/rss/kinh-doanh.rss", "business"),
)
PUBLISHERS = {"VnEconomy": "vneconomy.vn", "VnExpress": "vnexpress.net"}
US_EQUITY_PHRASE = (
    r"(?:chứng khoán|cổ phiếu|thị trường cổ phiếu|thị trường chứng khoán)\s+"
    r"(?:(?:công nghệ|chip|bán dẫn|ngân hàng|năng lượng|tài chính|ai|trí tuệ nhân tạo|"
    r"vốn hóa lớn|blue[- ]?chip|tăng trưởng)\s+){0,2}(?:của\s+)?(?:mỹ|hoa kỳ)"
)
US_MARKET = re.compile(
    rf"\b(?:{US_EQUITY_PHRASE}|thị trường mỹ|thị trường hoa kỳ|phố wall|wall street|nasdaq|dow jones|s\s*&\s*p\s*500|"
    r"nyse|nvidia|apple|tesla|microsoft|alphabet|amazon|meta platforms|broadcom|intel|micron|amd|oracle|palantir|berkshire)\b",
    re.I,
)
VN_MARKET = re.compile(
    r"\b(?:vn[ -]?index|vn30|hose|hnx|upcom|chứng khoán việt nam|thị trường việt nam|"
    r"khối ngoại|thanh khoản|cổ phiếu|cổ đông|cổ tức|niêm yết|chứng khoán)\b",
    re.I,
)
OTHER_MARKETS = re.compile(
    r"\b(?:(?:chứng khoán|cổ phiếu|thị trường) (?:châu|nhật|trung quốc|hàn quốc|đài loan|ấn độ|hồng kông)|"
    r"nikkei|hang seng|kospi|stoxx|shanghai composite|ftse)\b", re.I,
)
STOCK_CONTEXT = re.compile(r"\b(?:cổ phiếu|chứng khoán|cổ đông|thanh khoản|vốn hóa|phiên giao dịch|niêm yết|ipo|lợi nhuận|doanh thu|báo cáo tài chính)\b", re.I)
US_INDEX = re.compile(
    rf"\b(?:{US_EQUITY_PHRASE}|phố wall|wall street|nasdaq|dow jones|s\s*&\s*p\s*500|nyse)\b",
    re.I,
)


class BuildValidationError(RuntimeError):
    """Raised when staged build outputs fail the pre-publish validation gate."""


def _resolve_health_path():
    if HEALTH_STATE != DEFAULT_SITE / "health.json":
        return HEALTH_STATE
    if SITE != DEFAULT_SITE:
        return SITE / "health.json"
    return HEALTH_STATE


def strip_cache_fields(item):
    return {key: value for key, value in item.items() if key not in CACHE_EXCLUDED_FIELDS}


def market_for(title, section):
    if US_INDEX.search(title) or (US_MARKET.search(title) and STOCK_CONTEXT.search(title)):
        return "us"
    if section != "world" and VN_MARKET.search(title) and not OTHER_MARKETS.search(title):
        return "vn"
    return None


def canonical_url(raw, publisher):
    try:
        parts = urlsplit(raw.strip())
    except ValueError:
        return None
    host = PUBLISHERS[publisher]
    if parts.scheme != "https" or parts.netloc not in (host, f"www.{host}") or not parts.path.endswith((".htm", ".html")):
        return None
    return urlunsplit(("https", host, parts.path, "", ""))


def read_feed(feed):
    publisher, url, section = feed
    _LAST_FEED_ERROR.error = None
    request = Request(url, headers={"User-Agent": "VN-US Market Brief (public RSS reader)"})
    try:
        with urlopen(request, timeout=15) as response:
            body = response.read(2_000_001)
        if len(body) > 2_000_000 or b"<!DOCTYPE" in body.upper():
            raise ValueError("Unexpected RSS document")
        root = ElementTree.fromstring(body)
        items = root.findall("./channel/item")
        if not items:
            raise ValueError("RSS has no items")
    except (OSError, ValueError, ElementTree.ParseError) as error:
        _LAST_FEED_ERROR.error = f"{type(error).__name__}: {error}"
        print(f"Feed unavailable: {url} ({error})")
        return url, None

    articles = []
    for entry in items:
        title = " ".join(unescape(entry.findtext("title", "")).split())
        link = canonical_url(entry.findtext("link", ""), publisher)
        market = market_for(title, section)
        if not title or not link or not market:
            continue
        try:
            published = parsedate_to_datetime(entry.findtext("pubDate", ""))
            if published.tzinfo is None:
                continue
            published = published.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        articles.append({
            "title": title, "url": link, "publisher": publisher,
            "market": market, "published_at": published.isoformat(),
        })
    return url, articles


def _read_feed_with_meta(feed):
    publisher, url, section = feed
    _LAST_FEED_ERROR.error = None
    returned_url, articles = read_feed(feed)
    ok = articles is not None
    return {
        "publisher": publisher,
        "url": returned_url or url,
        "section": section,
        "articles": articles,
        "ok": ok,
        "article_count": len(articles) if ok else 0,
        "error": None if ok else (getattr(_LAST_FEED_ERROR, "error", None) or "Feed unavailable"),
    }


def select_articles(articles, now):
    active = {"vn": [], "us": []}
    urls = set()
    titles = set()
    for article in sorted(articles, key=lambda item: item["published_at"], reverse=True):
        market = article["market"]
        date = datetime.fromisoformat(article["published_at"])
        title_key = re.sub(r"[^\w]+", " ", article["title"].casefold()).strip()
        if (not now - timedelta(days=7) <= date <= now + timedelta(minutes=15)
                or article["url"] in urls or title_key in titles or len(active[market]) >= 16):
            continue
        urls.add(article["url"])
        titles.add(title_key)
        active[market].append(article)
    return active


def render_ticker_chips(item, registry_by_key):
    keys = item.get("tickers")
    if not isinstance(keys, list) or not keys:
        return ""
    chips = []
    seen = set()
    for key in keys:
        if not isinstance(key, str) or key in seen:
            continue
        seen.add(key)
        entry = registry_by_key.get(key)
        if not entry:
            continue
        market = quote(str(entry["market"]), safe="")
        symbol = quote(str(entry["symbol"]), safe="")
        label = f'{entry["symbol"]} · {entry["exchange"]}'
        chips.append(
            f'<a class="ticker-chip" href="ticker.html?market={market}&amp;symbol={symbol}">{escape(label)}</a>'
        )
    if not chips:
        return ""
    return '\n            <div class="story-tickers" aria-label="Mã cổ phiếu liên quan">' + "".join(chips) + "</div>"


def render_group(name, short, articles, registry_by_key=None):
    registry_by_key = registry_by_key or {}
    cards = []
    for item in articles:
        stamp = datetime.fromisoformat(item["published_at"]).astimezone(LOCAL_TIME)
        summary = (
            '\n            <p class="verified-summary"><strong>Tóm tắt BARTpho</strong>'
            f'<span>{escape(item["summary"])}</span></p>'
            if item.get("summary") else ""
        )
        chips = render_ticker_chips(item, registry_by_key)
        cards.append(f"""
          <li class="story">
            <p class="byline"><span>{escape(item["publisher"])}</span><time datetime="{stamp.isoformat()}">{stamp:%d/%m · %H:%M}</time></p>
            <a href="{escape(item["url"], quote=True)}" rel="noopener noreferrer" target="_blank">{escape(item["title"])}<span aria-hidden="true">↗</span></a>{chips}{summary}
          </li>""")
    body = (
        '<ul class="stories">' + "".join(cards) + '</ul>'
        if cards else '<p class="empty">Chưa có bài phù hợp trong bảy ngày gần nhất.</p>'
    )
    return f"""
      <section class="market" id="{short}" aria-labelledby="{short}-title">
        <header class="market-header"><h2 id="{short}-title">{name}</h2><span>{len(cards)} tin</span></header>
        {body}
      </section>"""


def render_html(state, registry=None):
    stamp = datetime.fromisoformat(state["updated_at"]).astimezone(LOCAL_TIME)
    status = "Một số nguồn đang gián đoạn. Trang giữ các tin còn trong thời hạn hiển thị." if state["unavailable"] else ""
    registry_by_key = {entry["key"]: entry for entry in registry} if registry else {}
    markets = (
        render_group("Việt Nam", "viet-nam", state["articles"]["vn"], registry_by_key)
        + render_group("Hoa Kỳ", "hoa-ky", state["articles"]["us"], registry_by_key)
    )
    note = f'<p class="notice">{status}</p>' if status else ""
    template = TEMPLATE.read_text(encoding="utf-8")
    for key, value in {
        "{{UPDATED_ISO}}": stamp.isoformat(), "{{UPDATED}}": f"{stamp:%H:%M · %d/%m/%Y}",
        "{{STATUS}}": note, "{{MARKETS}}": markets,
    }.items():
        template = template.replace(key, value)
    return template


def render(state, registry=None):
    (SITE / "index.html").write_text(render_html(state, registry), encoding="utf-8")


def _is_valid_iso_datetime(value):
    if not isinstance(value, str) or not value:
        return False
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        datetime.fromisoformat(normalized)
        return True
    except ValueError:
        return False


def _validate_html_file(path):
    errors = []
    if not path.exists():
        return ["index.html: missing staged file"]
    content = path.read_text(encoding="utf-8")
    if not content.strip():
        return ["index.html: empty content"]
    placeholder = PLACEHOLDER_RE.search(content)
    if placeholder:
        errors.append(f"index.html: unreplaced placeholder {placeholder.group(0)!r}")
    lowered = content.lower()
    if "<!doctype html>" not in lowered:
        errors.append("index.html: missing <!doctype html>")
    if "</html>" not in lowered:
        errors.append("index.html: missing closing </html>")
    return errors


def _validate_bulletin_file(path):
    errors = []
    if not path.exists():
        return ["bulletin.json: missing staged file"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError) as error:
        return [f"bulletin.json: invalid JSON ({error})"]
    if not isinstance(data, dict):
        return ["bulletin.json: root must be a JSON object"]
    if not _is_valid_iso_datetime(data.get("updated_at")):
        errors.append("bulletin.json: invalid updated_at timestamp")
    unavailable = data.get("unavailable")
    if not isinstance(unavailable, list) or not all(isinstance(u, str) for u in unavailable):
        errors.append("bulletin.json: unavailable must be a list of strings")
    articles = data.get("articles")
    if not isinstance(articles, dict) or not isinstance(articles.get("vn"), list) or not isinstance(articles.get("us"), list):
        return [*errors, "bulletin.json: articles must contain vn and us lists"]

    total_articles = 0
    article_urls = set()
    for market in ("vn", "us"):
        for idx, item in enumerate(articles[market]):
            if not isinstance(item, dict):
                errors.append(f"bulletin.json: articles.{market}[{idx}] must be an object")
                continue
            total_articles += 1
            title = item.get("title")
            url = item.get("url")
            publisher = item.get("publisher")
            item_market = item.get("market")
            if not isinstance(title, str) or not title.strip():
                errors.append(f"bulletin.json: articles.{market}[{idx}] missing title")
            if isinstance(url, str):
                parts = urlsplit(url)
                if parts.scheme != "https" or not parts.netloc:
                    errors.append(f"bulletin.json: articles.{market}[{idx}] invalid https url")
                else:
                    article_urls.add(url)
            else:
                errors.append(f"bulletin.json: articles.{market}[{idx}] missing url")
            if not isinstance(publisher, str) or not publisher.strip():
                errors.append(f"bulletin.json: articles.{market}[{idx}] missing publisher")
            if item_market != market:
                errors.append(f"bulletin.json: articles.{market}[{idx}] market mismatch")
            if not _is_valid_iso_datetime(item.get("published_at")):
                errors.append(f"bulletin.json: articles.{market}[{idx}] invalid published_at")
            if "tickers" in item and (
                not isinstance(item["tickers"], list) or not all(isinstance(t, str) for t in item["tickers"])
            ):
                errors.append(f"bulletin.json: articles.{market}[{idx}] tickers must be a list of strings")

    if total_articles == 0:
        errors.append("bulletin.json: contains 0 valid articles")

    if "events" in data:
        events = data["events"]
        if not isinstance(events, list):
            errors.append("bulletin.json: events must be a list")
        else:
            for idx, event in enumerate(events):
                if not isinstance(event, dict) or not isinstance(event.get("article_urls"), list):
                    errors.append(f"bulletin.json: events[{idx}] invalid article_urls")
                    continue
                for ref_url in event["article_urls"]:
                    if ref_url not in article_urls:
                        errors.append(f"bulletin.json: events[{idx}] references unknown url {ref_url!r}")
    return errors


def _validate_tickers_file(path):
    if not path.exists():
        return ["tickers.json: missing staged file"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError) as error:
        return [f"tickers.json: invalid JSON ({error})"]
    if not isinstance(data, list) or not data:
        return ["tickers.json: must be a non-empty list"]
    errors = []
    required = ("key", "market", "symbol", "exchange", "name")
    for idx, entry in enumerate(data):
        if not isinstance(entry, dict):
            errors.append(f"tickers.json: entry[{idx}] must be an object")
            continue
        for field in required:
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                errors.append(f"tickers.json: entry[{idx}] missing {field}")
    return errors


def _validate_health_file(path):
    if not path.exists():
        return ["health.json: missing staged file"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError) as error:
        return [f"health.json: invalid JSON ({error})"]
    if not isinstance(data, dict):
        return ["health.json: root must be a JSON object"]
    errors = []
    if not isinstance(data.get("schema_version"), int):
        errors.append("health.json: invalid schema_version")
    if not isinstance(data.get("note"), str) or not data["note"].strip():
        errors.append("health.json: missing survivorship-bias note")
    latest = data.get("latest")
    if not isinstance(latest, dict):
        errors.append("health.json: missing latest record")
    else:
        if latest.get("status") not in ("healthy", "degraded"):
            errors.append("health.json: latest.status must be healthy or degraded")
        if not _is_valid_iso_datetime(latest.get("started_at")):
            errors.append("health.json: invalid latest.started_at")
        if not _is_valid_iso_datetime(latest.get("finished_at")):
            errors.append("health.json: invalid latest.finished_at")
        if not isinstance(latest.get("duration_sec"), dict):
            errors.append("health.json: invalid latest.duration_sec")
    runs = data.get("runs")
    if not isinstance(runs, list) or not runs:
        errors.append("health.json: runs must be a non-empty list")
    return errors


def validate_build_outputs(staged_paths):
    """Hard-fail validation gate executed on staged temp files before os.replace()."""
    validators = {
        "index.html": _validate_html_file,
        "bulletin.json": _validate_bulletin_file,
        "tickers.json": _validate_tickers_file,
        "health.json": _validate_health_file,
    }
    errors = []
    for name, validator in validators.items():
        staged = staged_paths.get(name)
        if staged is None:
            errors.append(f"{name}: not staged")
            continue
        errors.extend(validator(Path(staged)))
    return errors


def _write_temp_file(target_path, content):
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_path.parent,
            prefix=f".{target_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
        return tmp_path
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def main():
    started_at = datetime.now(timezone.utc).replace(microsecond=0)
    build_start = monotonic()
    now = started_at
    health_path = _resolve_health_path()
    index_path = SITE / "index.html"

    prior = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"articles": {}}
    prior_summarized_count = sum(
        1
        for stories in prior.get("articles", {}).values()
        if isinstance(stories, list)
        for item in stories
        if isinstance(item, dict) and isinstance(item.get("summary"), str) and item["summary"].strip()
    )
    prior_health = ops.load_health_document(health_path)

    rss_start = monotonic()
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        feed_results = list(pool.map(_read_feed_with_meta, FEEDS))
    rss_duration = monotonic() - rss_start

    unavailable = [item["url"] for item in feed_results if not item["ok"]]
    if len(unavailable) == len(FEEDS):
        raise SystemExit("All feeds unavailable; previous publication stays live.")
    current = [article for item in feed_results if item["ok"] for article in item["articles"]]
    previous = [strip_cache_fields(item) for stories in prior["articles"].values() for item in stories]
    cached = json.loads(SUMMARY_CACHE.read_text(encoding="utf-8")) if SUMMARY_CACHE.exists() else {}
    cached = {url: strip_cache_fields(item) for url, item in cached.items()}
    for item in previous:
        cached.setdefault(item["url"], strip_cache_fields(item))
    cutoff = now - timedelta(days=8)
    cached = {url: item for url, item in cached.items() if datetime.fromisoformat(item["published_at"]) >= cutoff}
    selected = select_articles(current + previous, now)
    if not any(selected.values()):
        raise SystemExit("No articles matched; previous publication stays live.")

    summarize_start = monotonic()
    summarize_stats = None
    try:
        summarize_stats = summarize_articles(selected, cached, now)
        if not isinstance(summarize_stats, dict):
            summarize_stats = {}
    except Exception as error:
        # Hub and inference failures must never prevent the feed from publishing.
        print(f"BARTpho unavailable ({type(error).__name__}); publishing verified excerpts and title links.")
        summarize_stats = {
            "inference_error": f"{type(error).__name__}: {error}",
            "runtime_failed_urls": [
                item["url"]
                for items in selected.values()
                for item in items
                if not item.get("summary") and not item.get("summary_revision") and not item.get("summary_retry_at")
            ],
        }
    summarize_duration = monotonic() - summarize_start

    for items in selected.values():
        cached.update((item["url"], strip_cache_fields(item)) for item in items)

    render_start = monotonic()
    registry = load_registry()
    public_articles = {
        market: [{key: item[key] for key in ("title", "url", "publisher", "market", "published_at", "summary") if key in item}
                 for item in items]
        for market, items in selected.items()
    }
    articles = tag_articles(public_articles, registry)
    state = {"updated_at": now.isoformat(), "unavailable": unavailable, "articles": articles}
    html_text = render_html(state, registry)
    state_text = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    tickers_text = json.dumps(registry, ensure_ascii=False, indent=2) + "\n"
    render_duration = monotonic() - render_start

    finished_at = datetime.now(timezone.utc).replace(microsecond=0)
    durations = {
        "rss": rss_duration,
        "summarize": summarize_duration,
        "render": render_duration,
        "total": monotonic() - build_start,
    }
    run_record = ops.build_health_record(
        started_at=started_at,
        finished_at=finished_at,
        durations=durations,
        feed_results=feed_results,
        articles_by_market=articles,
        raw_selected_by_market=selected,
        prior_summarized_count=prior_summarized_count,
        summarize_stats=summarize_stats,
    )
    health_doc = ops.update_health_document(prior_health, run_record)
    health_text = json.dumps(health_doc, ensure_ascii=False, indent=2) + "\n"

    staged_paths = {}
    replaced = set()
    try:
        staged_paths["index.html"] = _write_temp_file(index_path, html_text)
        staged_paths["bulletin.json"] = _write_temp_file(STATE, state_text)
        staged_paths["tickers.json"] = _write_temp_file(TICKERS_STATE, tickers_text)
        staged_paths["health.json"] = _write_temp_file(health_path, health_text)
        errors = validate_build_outputs(staged_paths)
        if errors:
            raise BuildValidationError("; ".join(errors))
        targets = {
            "index.html": index_path,
            "bulletin.json": STATE,
            "tickers.json": TICKERS_STATE,
            "health.json": health_path,
        }
        for name, dest_path in targets.items():
            os.replace(staged_paths[name], dest_path)
            replaced.add(name)
    except BuildValidationError as error:
        print(f"Validation gate failed: {error}")
        raise SystemExit(f"Validation gate failed: {error}")
    finally:
        for name, tmp_path in staged_paths.items():
            if name not in replaced and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    cache_text = json.dumps(cached, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    cache_tmp = _write_temp_file(SUMMARY_CACHE, cache_text)
    try:
        os.replace(cache_tmp, SUMMARY_CACHE)
    finally:
        if cache_tmp.exists():
            try:
                cache_tmp.unlink()
            except OSError:
                pass

    ops.write_github_step_summary(run_record)
    print(
        f"Built bulletin ({run_record['status']}):",
        " ".join(f"{key}={len(items)}" for key, items in selected.items()),
    )


if __name__ == "__main__":
    main()
